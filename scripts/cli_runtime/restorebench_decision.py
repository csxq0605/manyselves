"""RestoreBench as an environment for the decision-authority policies.

Runs inside RestoreBench's own Python 3.11 environment (RestoreBench pins
Python <3.12, ManySelves needs >=3.12), so the policy module is loaded by file
path instead of importing the ManySelves package. Program-only baselines need
no model; agent policies need a completion command and are not run by default.

Every episode is exported as a RestoreBench attempt file so the benchmark's own
scorer (`restorebench-score --batch`) judges it independently. Two success
contracts are recorded, because they differ: the standalone scorer counts any
convergence as SUCCESS, while the benchmark's runner (and its witnesses) also
require the non-voltage feasibility constraints. This environment's ``solved``
uses the stricter runner contract.

    uv run --python 3.11 python scripts/cli_runtime/restorebench_decision.py \
        --restorebench /path/to/RestoreBench --grid ieee118 --budgets 24 96 384 --out runs/rb-program
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import math
import sys
import time
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve()
DECISION = HERE.parents[2] / "manyselves" / "runtime" / "cli_agents" / "decision.py"


def load_decision():
    spec = importlib.util.spec_from_file_location("ms_decision", DECISION)
    module = importlib.util.module_from_spec(spec)
    sys.modules["ms_decision"] = module
    spec.loader.exec_module(module)
    return module


D = load_decision()


class RestoreBenchEnv:
    """One RestoreBench scenario. A state is the tuple of committed actions (canonical JSON)."""

    max_steps = 10

    def __init__(self, scenario_id: str, data_dir: Path) -> None:
        import pandapower as pp
        from pydantic import TypeAdapter
        from restorebench.agents.progress import MIN_ABSOLUTE_CHANGE, meaningful_change
        from restorebench.physics import actions as rb_actions
        from restorebench.physics.feasibility import satisfies_non_voltage_constraints
        from restorebench.schemas.actions import Action
        from restorebench.tools.power_flow import run_ac_pf

        self.name = f"restorebench/{data_dir.name}/{scenario_id}"
        self.scenario_id = scenario_id
        self.noise_floor = MIN_ABSOLUTE_CHANGE
        self._meaningful_change = meaningful_change
        self._rb = rb_actions
        self._feasible = satisfies_non_voltage_constraints
        self._pf = run_ac_pf
        self._adapter = TypeAdapter(Action)
        base = pp.from_json(str(data_dir / "full" / f"{scenario_id}.json"))
        self._cache: dict[tuple[str, ...], tuple[Any, Any]] = {(): (base, run_ac_pf(base))}
        self.wall_seconds = 0.0

    # -- helpers
    @staticmethod
    def key(action: Any) -> str:
        return json.dumps(action.model_dump(mode="json"), sort_keys=True)

    def _q_context(self, result: Any) -> dict[int, str]:
        diagnostics = result.diagnostics
        gens = diagnostics.gens_at_q_limit if diagnostics is not None else []
        return {int(g): "Q_LIMITED_UPPER" for g in gens}

    def _node(self, state: tuple[str, ...]) -> tuple[Any, Any]:
        if state not in self._cache:
            parent_net, parent_result = self._node(state[:-1])
            child = self._apply(parent_net, parent_result, state[-1])
            if child is None:
                raise ValueError(f"illegal action in state path: {state[-1]}")
            self._cache[state] = child
        return self._cache[state]

    def _apply(self, net: Any, result: Any, action_json: str) -> tuple[Any, Any] | None:
        action = self._adapter.validate_python(json.loads(action_json))
        q_context = self._q_context(result)
        if not self._rb.get_qv_action_applicability(net, action, q_context).applicable:
            return None
        started = time.perf_counter()
        changed = self._rb.apply_qv_action(net, action, q_context)
        solved = self._pf(changed)
        self.wall_seconds += time.perf_counter() - started
        return changed, solved

    def _verdict(self, result: Any) -> Any:
        if result.converged:
            ok = self._feasible(result.feasibility)
            return D.Verdict(solved=ok, distance=0.0 if ok else math.inf, detail={"converged": True, "feasible": ok})
        overstress = result.diagnostics.overstress if result.diagnostics is not None else None
        return D.Verdict(solved=False, distance=math.inf if overstress is None else float(overstress),
                         detail={"converged": False})

    # -- Environment protocol
    def reset(self) -> tuple[str, ...]:
        return ()

    def legal_actions(self, state: tuple[str, ...]) -> list[str]:
        net, result = self._node(state)
        return [self.key(a) for a in self._rb.enumerate_legal_qv_actions(net, self._q_context(result))]

    def simulate(self, state: tuple[str, ...], action: str) -> tuple[tuple[str, ...], Any]:
        child_state = state + (action,)
        if child_state not in self._cache:
            net, result = self._node(state)
            child = self._apply(net, result, action)
            if child is None:
                return state, D.Verdict(solved=False, distance=math.inf, feasible=False)
            self._cache[child_state] = child
        return child_state, self._verdict(self._cache[child_state][1])

    def judge(self, state: tuple[str, ...]) -> Any:
        return self._verdict(self._node(state)[1])

    def improves(self, before: float, after: float) -> bool:
        if math.isinf(after):
            return False
        if math.isinf(before):
            return True
        change = self._meaningful_change(before, after)
        return change is not None and change > 0

    def describe(self, state: tuple[str, ...]) -> str:
        verdict = self.judge(state)
        return f"{len(state)} maneuvers applied; overstress={verdict.distance:g}; converged={verdict.detail.get('converged')}"


def attempt_payload(env: RestoreBenchEnv, result: Any, source: str) -> dict[str, Any]:
    maneuvers = []
    for step in result.steps:
        try:
            maneuvers.append({"action": json.loads(step.action)})
        except json.JSONDecodeError:
            maneuvers.append({"action": step.action})
    return {"scenario_id": env.scenario_id, "maneuvers": maneuvers, "source": source}


def scenario_ids(data_dir: Path) -> list[str]:
    manifest = json.loads((data_dir / "manifest.json").read_text(encoding="utf-8"))
    return [entry["scenario_id"] for entry in manifest["scenarios"]]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--restorebench", type=Path, required=True)
    parser.add_argument("--grid", choices=("ieee118", "pegase89"), default="ieee118")
    parser.add_argument("--budgets", type=int, nargs="+", default=[24, 96, 384])
    parser.add_argument("--width", type=int, default=8)
    parser.add_argument("--limit", type=int, default=0, help="only the first N scenarios (0 = all)")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)

    sys.path.insert(0, str(args.restorebench))
    data_dir = args.restorebench / "dataset" / args.grid
    ids = scenario_ids(data_dir)
    if args.limit:
        ids = ids[: args.limit]
    for budget in args.budgets:
        out_dir = args.out / args.grid / f"program_only-b{budget}"
        out_dir.mkdir(parents=True, exist_ok=True)
        rows = []
        for scenario_id in ids:
            env = RestoreBenchEnv(scenario_id, data_dir)
            result = D.program_only(env, budget=budget, width=args.width)
            row = {**result.row(), "scenario_id": scenario_id, "solver_seconds": round(env.wall_seconds, 3)}
            rows.append(row)
            (out_dir / f"{scenario_id}.json").write_text(
                json.dumps(attempt_payload(env, result, f"program_only-b{budget}"), indent=2), encoding="utf-8")
            print(json.dumps(row), flush=True)
        (args.out / args.grid / f"program_only-b{budget}.jsonl").write_text(
            "\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
