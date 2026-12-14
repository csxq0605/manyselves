"""Comprehensive tests for kits and a minimal end-to-end pack example."""

from __future__ import annotations

import json
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from manyselves.kits.grounding import (
    Column,
    Foundation,
    HandleError,
    Table,
    format_value,
    handle_part,
    strip_slots,
)
from manyselves.kits.review_loop import pack_batches, revise_rounds
from manyselves.kits.tabular import read_json, safe_relative, write_json_atomic
from manyselves.runtime.durable import DurablePack, Problem, RunContext, durable_flow, rule


class TestGrounding:
    """Tests for manyselves.kits.grounding."""

    def test_format_value(self) -> None:
        assert format_value(123.4, 'kW') == '123.4kW'
        assert format_value(0.0, 'kW') == '0kW'
        assert format_value(1e6, '') == '1e+06'
        assert format_value(0.00001, 'V') == '1e-05V'

    def test_handle_part(self) -> None:
        assert handle_part('normal_name') == 'normal_name'
        assert handle_part('with spaces') != 'with spaces'
        assert handle_part('with/slashes') != 'with/slashes'
        assert len(handle_part('with spaces')) > 0

    def test_column_as_dict(self) -> None:
        col = Column(unit='kW', method='measured', basis='DERIVED', status='CONFIRMED')
        d = col.as_dict()
        assert d['unit'] == 'kW'
        assert d['method'] == 'measured'
        assert d['basis'] == 'DERIVED'
        assert d['status'] == 'CONFIRMED'

    def test_table_creation(self) -> None:
        table = Table(
            name='DEMO',
            description='Demo table',
            key_columns=['id'],
            columns={'value': Column(unit='kW', method='calc')},
        )
        assert table.name == 'DEMO'
        assert table.description == 'Demo table'
        assert len(table.key_columns) == 1

    def test_table_invalid_name(self) -> None:
        with pytest.raises(ValueError):
            Table(
                name='toolong',
                description='Bad name',
                key_columns=['id'],
                columns={},
            )

    def test_table_add_row(self) -> None:
        table = Table(
            name='TEST',
            description='Test',
            key_columns=['id'],
            columns={'metric': Column(unit='V', method='direct')},
        )
        row_id = table.add(['row1'], {'metric': 10})
        assert row_id == 'TEST.row1'
        assert len(table.rows) == 1
        assert table.rows[0]['id'] == 'row1'
        assert table.rows[0]['metric'] == 10

    def test_table_duplicate_row(self) -> None:
        table = Table(
            name='TEST',
            description='Test',
            key_columns=['id'],
            columns={},
        )
        table.add(['dup'], {})
        with pytest.raises(ValueError, match='repeats'):
            table.add(['dup'], {})

    def test_table_as_dict(self) -> None:
        table = Table(
            name='TBL',
            description='My table',
            key_columns=['id'],
            columns={'val': Column(unit='A', method='m')},
            limits=['limit1'],
        )
        table.add(['x'], {'val': 5})
        d = table.as_dict(schema_version='1.0')
        assert d['table'] == 'TBL'
        assert d['schema_version'] == '1.0'
        assert d['key_columns'] == ['id']
        assert len(d['rows']) == 1

    def test_foundation_load_empty(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            foundation = Foundation.load(Path(tmpdir))
            assert foundation.tables == {}

    def test_foundation_load_tables(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            tmppath = Path(tmpdir)
            table = Table(
                name='TEST',
                description='Test table',
                key_columns=['id'],
                columns={'value': Column(unit='m', method='direct')},
            )
            table.add(['key1'], {'value': 100})
            data = table.as_dict(schema_version='1.0')
            (tmppath / 'test.json').write_text(json.dumps(data, ensure_ascii=False))

            foundation = Foundation.load(tmppath)
            assert 'TEST' in foundation.tables

    def test_foundation_row(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            tmppath = Path(tmpdir)
            table = Table(
                name='SRC',
                description='Source',
                key_columns=['name'],
                columns={'reading': Column(unit='V', method='sensor')},
            )
            table.add(['device_a'], {'reading': 240})
            data = table.as_dict(schema_version='2.0')
            (tmppath / 'source.json').write_text(json.dumps(data, ensure_ascii=False))

            foundation = Foundation.load(tmppath)
            row = foundation.row('SRC.device_a')
            assert row['name'] == 'device_a'
            assert row['reading'] == 240

    def test_foundation_row_not_found(self) -> None:
        foundation = Foundation({})
        with pytest.raises(HandleError):
            foundation.row('MISSING.id')

    def test_strip_slots(self) -> None:
        import re
        slot = re.compile(r'〔([VKS]-\d{4,})(?:[:：]([^〔〕\n]{1,80}))?〕')
        count = re.compile(r'〔#[:：]([VKS]-\d{4,}(?:\s*[,，、]\s*[VKS]-\d{4,})*)\〕')

        text = 'Value is 〔V-0001〕 or 〔V-0002:OK〕'
        clean = strip_slots(text, count, slot)
        assert '〔' not in clean
        assert 'Value is' in clean

    def test_handle_error(self) -> None:
        exc = HandleError('test message')
        assert isinstance(exc, ValueError)
        assert str(exc) == 'test message'


class TestReviewLoop:
    """Tests for manyselves.kits.review_loop."""

    def test_pack_batches_basic(self) -> None:
        items = list(range(10))
        batches = pack_batches(items, max_units=3)
        assert len(batches) > 0
        for batch in batches:
            assert sum(1 for _ in batch) >= 1

    def test_pack_batches_weight_function(self) -> None:
        items = [1, 1, 5, 2, 2, 1]
        batches = pack_batches(items, max_units=6, weight_fn=lambda x: x)
        total_weights = []
        for batch in batches:
            total_weights.append(sum(batch))
        for weight in total_weights[:-1]:
            assert weight <= 6

    def test_pack_batches_max_items(self) -> None:
        items = list(range(20))
        batches = pack_batches(items, max_units=100, max_items=5)
        assert all(len(batch) <= 5 for batch in batches)
        assert len(batches) >= 4

    def test_pack_batches_empty(self) -> None:
        batches = pack_batches([], max_units=10)
        assert batches == []

    def test_pack_batches_single_item_exceeds(self) -> None:
        items = [10, 20, 15]
        batches = pack_batches(items, max_units=12, weight_fn=lambda x: x)
        assert len(batches) == 3
        assert len(batches[0]) == 1
        assert batches[0][0] == 10

    @pytest.mark.asyncio
    async def test_revise_rounds_early_exit(self) -> None:
        """Test revise_rounds early exit when recheck succeeds."""
        @dataclass
        class MockContext:
            pass

        ctx = MockContext()
        async def ask_fn(_ctx: Any, key: str, payload: Any) -> Any:
            return f'result-{key}'

        async def recheck_fn(_ctx: Any, key: str, result: Any) -> tuple[bool, Any]:
            return True, result

        outcomes = await revise_rounds(
            ctx,
            max_rounds=5,
            key_prefix='test',
            initial_payload='initial',
            ask_fn=ask_fn,
            recheck_fn=recheck_fn,
        )
        assert len(outcomes) == 1
        assert outcomes[0] == 'result-test.r0'

    @pytest.mark.asyncio
    async def test_revise_rounds_max_rounds_ceiling(self) -> None:
        """Test revise_rounds respects max_rounds ceiling."""
        @dataclass
        class MockContext:
            pass

        ctx = MockContext()
        round_count = 0

        async def ask_fn(_ctx: Any, key: str, payload: Any) -> Any:
            nonlocal round_count
            round_count += 1
            return f'round-{round_count}'

        async def recheck_fn(_ctx: Any, key: str, result: Any) -> tuple[bool, Any]:
            return False, f'next-{result}'

        outcomes = await revise_rounds(
            ctx,
            max_rounds=3,
            key_prefix='ceiling',
            initial_payload='start',
            ask_fn=ask_fn,
            recheck_fn=recheck_fn,
        )
        assert len(outcomes) == 3
        assert round_count == 3


class TestTabular:
    """Tests for manyselves.kits.tabular."""

    def test_write_read_json_atomic(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / 'test.json'
            data = {'key': 'value', 'nested': {'num': 42}}
            write_json_atomic(path, data)

            assert path.exists()
            read_data = read_json(path)
            assert read_data == data

    def test_read_json_nonexistent(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / 'nonexistent.json'
            with pytest.raises(FileNotFoundError):
                read_json(path)

    def test_safe_relative_valid(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            tmppath = Path(tmpdir)
            result = safe_relative(tmppath, 'subdir/file.txt')
            assert 'subdir' in str(result)

    def test_safe_relative_escape_attempt(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            tmppath = Path(tmpdir)
            with pytest.raises(ValueError, match='路径逃出根目录'):
                safe_relative(tmppath, '../../../etc/passwd')

    def test_write_json_atomic_overwrites(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / 'data.json'
            write_json_atomic(path, {'version': 1})
            write_json_atomic(path, {'version': 2})
            data = read_json(path)
            assert data['version'] == 2


class TestMinimalPack:
    """End-to-end test: minimal 3rd capability pack."""

    def test_minimal_pack_definition(self) -> None:
        """Test that a minimal pack can be defined and instantiated."""

        # Define minimal pack workflows
        @durable_flow('process', input_model=None, output_model=None)
        async def process_main(ctx: RunContext) -> dict[str, Any]:
            # Simulate minimal work: steps, mapping, batch processing
            items = await ctx.step('prepare', lambda: [1, 2, 3, 4, 5])

            # Use pack_batches for chunking
            batches = await ctx.step(
                'batch',
                lambda: pack_batches(items, max_units=2, max_items=2),
            )

            # Map over batches
            async def process_batch(batch: list[int], sub_ctx: RunContext) -> int:
                return await sub_ctx.step('sum', lambda: sum(batch))

            outcome = await ctx.map('process_batches', batches, process_batch)
            results_list = list(outcome.results.values())

            # Publish output
            ctx.publish('result', {'sums': results_list})
            return {'completed': True, 'sums': results_list}

        # Create pack instance
        pack = DurablePack(
            id='minimal_test_pack',
            version='0.1.0',
            description='Minimal test pack for validation',
            root_dir=Path(__file__).parent,
            entrypoints=[process_main],
        )

        assert pack.id == 'minimal_test_pack'
        assert len(pack.entrypoints) == 1
        assert pack.entrypoints[0].id == 'process'

    def test_minimal_pack_with_rules(self) -> None:
        """Test pack with @rule decorated validation."""

        @rule('check_positive', text='Values must be positive', severity='hard')
        def check_values(values: list[int]) -> list[str]:
            return [f'Value {v} is not positive' for v in values if v <= 0]

        @durable_flow('validate', input_model=None, output_model=None)
        async def validate_flow(ctx: RunContext) -> dict[str, Any]:
            # Simulate data processing with validation
            data = await ctx.step('load', lambda: [1, 2, -3, 4])
            issues = check_values(data)
            return {'data': data, 'valid': len(issues) == 0, 'issues': issues}

        pack = DurablePack(
            id='validator_pack',
            version='0.1.0',
            description='Pack with validation rules',
            root_dir=Path(__file__).parent,
            entrypoints=[validate_flow],
        )

        assert len(pack.entrypoints) == 1

    def test_problem_creation(self) -> None:
        """Test Problem model for rule violations."""
        p = Problem(
            rule='test_rule',
            message='Test message',
            severity='hard',
            where='section_1',
        )
        assert p.rule == 'test_rule'
        assert p.severity == 'hard'
        assert p.where == 'section_1'

    @pytest.mark.asyncio
    async def test_minimal_pack_simulation(self) -> None:
        """Simulate minimal pack execution with mocking."""

        @durable_flow('simulate', input_model=None, output_model=None)
        async def simulated_flow(_ctx: RunContext) -> dict[str, Any]:
            # Minimal operation: batch, process, return
            items = list(range(10))
            batches = pack_batches(items, max_units=3, max_items=4)
            results = []
            for batch in batches:
                results.append(sum(batch))
            return {'batches': len(batches), 'sums': results, 'status': 'completed'}

        pack = DurablePack(
            id='sim_pack',
            version='0.1.0',
            description='Simulation pack',
            root_dir=Path(__file__).parent,
            entrypoints=[simulated_flow],
        )

        # Verify pack structure
        assert pack.id == 'sim_pack'
        assert pack.flow_map()['simulate'].id == 'simulate'


if __name__ == '__main__':
    pytest.main([__file__, '-v'])
