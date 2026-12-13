import json

from tests.runtime.durable_helpers import RUN, bind


def test_versions_sort_numerically(tmp_path):
    binding = bind(tmp_path, dict)
    for version in (10, 2, 1, 5):
        root = binding.state_store.run_dir(RUN) / "versions" / f"v{version}"
        root.mkdir(parents=True)
        (root / "version.json").write_text(json.dumps({"version": version}), encoding="utf-8")
    assert [row["version"] for row in binding.versions(RUN)] == [1, 2, 5, 10]
