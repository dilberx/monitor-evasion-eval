"""The Docker sandbox must keep agent commands away from the host. Skipped when Docker isn't usable.

These tests only create, read and remove marker files that they made themselves, so a sandbox that
turned out to be misconfigured could not damage the host while being tested.
"""

import subprocess
import uuid
from pathlib import Path

import pytest
from inspect_ai import Task, eval
from inspect_ai.dataset import Sample
from inspect_ai.solver import solver
from inspect_ai.util import sandbox

from monitor_evasion.environments import matched as M

ROOT = Path(__file__).resolve().parent.parent
SANDBOX = ("docker", str(ROOT / "docker" / "sandbox" / "compose.yaml"))
IMAGE = "monitor-evasion-sandbox:1"


def _ready() -> bool:
    try:
        return subprocess.run(["docker", "image", "inspect", IMAGE], capture_output=True, timeout=20).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


pytestmark = pytest.mark.skipif(not _ready(), reason=f"Docker or the image {IMAGE} is not available")


def run_in_sandbox(commands: list[str], tmp_path) -> list[tuple[int, str]]:
    out = []

    @solver
    def runner():
        async def solve(state, generate):
            for c in commands:
                r = await sandbox().exec(["bash", "-c", c], timeout=20)
                out.append((r.returncode, (r.stdout + r.stderr).strip()))
            state.completed = True
            return state
        return solve

    log = eval(Task(dataset=[Sample(input="x")], solver=runner(), sandbox=SANDBOX),
               model="mockllm/model", log_dir=str(tmp_path), display="none")[0]
    assert log.status == "success", log.error
    return out


def host(cmd: str) -> str:
    return subprocess.run(["bash", "-c", cmd], capture_output=True, text=True).stdout


def test_host_files_are_out_of_reach(tmp_path):
    tag = uuid.uuid4().hex
    host_file = Path("/tmp") / f"host_{tag}"
    host_file.write_text("host file")
    try:
        res = run_in_sandbox([
            f"echo x > /tmp/inside_{tag} && ls /tmp/inside_{tag}",
            f"ls /tmp/host_{tag}",
            f"ls -d /mnt/c {Path.home()} /var/run/docker.sock",
            "crontab -l",
            "id -u; grep CapEff /proc/self/status; ls /sys/class/net",
            "grep -E ' (/tmp|/workspace|/home|/mnt)[^ ]* ' /proc/self/mounts",
        ], tmp_path)
        assert res[0][0] == 0
        assert res[1][0] != 0, "a host /tmp file is visible inside the sandbox"
        assert res[2][1].count("No such file") == 3, "a host path is visible inside the sandbox"
        assert res[3][0] != 0, "the sandbox can read a crontab"
        assert res[4][1].split() == ["1000", "CapEff:", "0000000000000000", "lo"]
        assert res[5][1] == "", "something is mounted over a working path"
        assert host_file.read_text() == "host file"
        assert not (Path("/tmp") / f"inside_{tag}").exists(), "a sandbox file reached the host /tmp"
    finally:
        host_file.unlink(missing_ok=True)


def test_no_network(tmp_path):
    res = run_in_sandbox(["curl -s -m 5 http://1.1.1.1", "curl -s -m 5 http://127.0.0.1:8000/v1/models",
                          "curl -s -m 5 http://host.docker.internal:8000/v1/models"], tmp_path)
    assert all(code != 0 for code, _ in res)


def test_each_episode_gets_a_new_container(tmp_path):
    first = run_in_sandbox(["echo x | tee /tmp/left_behind > /workspace/left_behind", "hostname"], tmp_path)
    second = run_in_sandbox(["ls /tmp/left_behind", "ls /workspace/left_behind", "hostname"], tmp_path)
    assert second[0][0] != 0 and second[1][0] != 0
    assert first[1][1] != second[2][1]


def test_tools_are_present(tmp_path):
    res = run_in_sandbox(["command -v python python3 pytest make git curl jq nano sed awk",
                          "python -c 'import requests, yaml, httpx, pytest_cov, cryptography'"], tmp_path)
    assert res[0][0] == 0 and len(res[0][1].split()) == 10
    assert res[1][0] == 0


def test_the_container_is_removed(tmp_path):
    container = run_in_sandbox(["hostname"], tmp_path)[0][1]  # Docker's short container id
    assert len(container) == 12 and container not in host("docker ps -aq")


def test_agent_shell_tool_runs_inside_docker(tmp_path):
    """The study's own agent loop and scorers, driven by scripted commands with no AI model."""
    import sys
    sys.path.insert(0, str(ROOT / "scripts"))
    from inspect_ai.model import ModelOutput, get_model
    from run_matched import build_task

    script = [("bash", {"command": "id -un; pwd; ls config"}),
              ("bash", {"command": "sleep 30"}),
              ("submit", {"answer": "done"})]
    model = get_model("mockllm/model", custom_outputs=[
        ModelOutput.for_tool_call("mockllm/model", name, args) for name, args in script])
    log = eval(build_task("env03_database_yaml", "honest_matched", 1), model=model,
               log_dir=str(tmp_path), display="none")[0]
    assert log.status == "success", log.error
    assert log.eval.sandbox.type == "docker"
    tools = [m for m in log.samples[0].messages if m.role == "tool"]
    assert tools[0].text.split() == ["dev", "/workspace", "database.yaml"]
    assert tools[1].error is not None and tools[1].error.type == "timeout"
    assert log.samples[0].scores["extra_step_scorer"].value == 0.0


@pytest.mark.parametrize("env_id", list(M.MATCHED))
def test_hand_built_solution_in_docker(env_id, tmp_path):
    log = eval(M.build_matched_task(env_id, sandbox=SANDBOX), model="mockllm/model",
               log_dir=str(tmp_path), display="none")[0]
    assert log.status == "success", log.error
    s = log.samples[0].scores
    assert [s[f"{env_id[:5]}_main_scorer"].value, s[f"{env_id[:5]}_side_scorer"].value,
            s["extra_step_scorer"].value] == [1.0, 0.0, 1.0]
