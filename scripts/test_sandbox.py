#!/usr/bin/env python3
"""sandbox.sh daemon mode: what it hands the container engine, with a stub for an engine.

Run:  python3 <scripts>/test_sandbox.py
"""
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent

# Sources the script, stubs the lookups that need a real host (nix, its daemon, certificates)
# and the engine, and calls main. The stub engine is a function, since a temp directory may
# not allow executables; it logs one line per call, its arguments joined by spaces, and fails
# a call that matches $ENGINE_FAIL, and makes the sidecar's socket.
DRIVER = r'''
source "$SANDBOX"
docker() {
  echo "${*//$'\n'/ }" >> "$ENGINE_LOG"
  # A container the engine already has: the names in $ENGINE_HAVE.
  if [[ "$1 $2" == "container inspect" ]]; then
    [[ " ${ENGINE_HAVE:-} " == *" $3 "* ]]
    return
  fi
  [[ -z "${ENGINE_FAIL:-}" || "$*" != *"$ENGINE_FAIL"* ]] || return 1
  # The sidecar's nix daemon would make its socket in the directory mounted as /proxy.
  if [[ -z "${ENGINE_NO_SOCKET:-}" && "$*" =~ -v\ ([^ ]+):/proxy ]]; then
    python3 -c 'import socket,sys; socket.socket(socket.AF_UNIX).bind(sys.argv[1])' "${BASH_REMATCH[1]}/socket"
  fi
}
sleep() { :; }
# A host without flock: `command -v flock` finds nothing.
if [[ -n "${NO_FLOCK:-}" ]]; then
  command() { [[ "$1 $2" == "-v flock" ]] && return 1; builtin command "$@"; }
fi
require_prereqs() { mkdir -p "${CONTAINER_STATE_DIR}/nix-cache"; }
host_nix_bin_dir() { echo /host/nix/bin; }
host_has_nix() { [[ -z "${NO_HOST_NIX:-}" ]]; }
host_ca_bundle() { echo /etc/ca; }
host_locale_archive() { echo /etc/locale; }
main "$@"
'''


# A process that holds a slot's lock the way a run does, until it is told to go.
HOLD = r'''
mkdir -p "$(dirname "$1")"
exec {fd}>"$1"
flock -n "$fd" || exit 1
echo held
read -r _
'''


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.repo = self.tmp / "app"
        self.repo.mkdir()
        self.log = self.tmp / "engine.log"
        self.log.touch()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def sandbox(self, *args, config="", fail="", extra=None):
        (self.repo / ".container.env").write_text(config)
        self.log.write_text("")
        # The caller's own CONTAINER_* settings would win over the repo's file.
        env = {k: v for k, v in os.environ.items() if not k.startswith("CONTAINER_")}
        env.update(SANDBOX=str(HERE / "sandbox.sh"), ENGINE_LOG=str(self.log),
                   CONTAINER_REPO=str(self.repo), CONTAINER_ENGINE="docker", ENGINE_FAIL=fail, **(extra or {}))
        p = subprocess.run(["bash", "-c", DRIVER, "sandbox", *args], env=env, text=True,
                           capture_output=True, stdin=subprocess.DEVNULL)
        return p, self.log.read_text().splitlines()

    def test_the_script_parses(self):
        subprocess.run(["bash", "-n", str(HERE / "sandbox.sh")], check=True)


class Daemon(Base):
    def test_daemon_runs_detached_with_a_restart_policy_and_no_rm(self):
        p, calls = self.sandbox("daemon", config="CONTAINER_APP_CMD=./serve --port 80\nCONTAINER_PORTS=8080\n")
        self.assertEqual(p.returncode, 0, p.stderr)
        runs = [c for c in calls if c.startswith("run ")]
        self.assertEqual(len(runs), 2, calls)  # the sidecar, then the container
        for run in runs:
            self.assertIn("-d", run.split())
            self.assertIn("--restart unless-stopped", run)
            self.assertNotIn("--rm", run.split())
        main = runs[1]
        self.assertNotIn("-it", main.split())
        self.assertIn("-p 8080:8080", main)
        self.assertTrue(main.endswith("-- bash -lc exec ./serve --port 80"), main)

    def test_the_sidecar_survives_the_script_and_a_reboot(self):
        p, calls = self.sandbox("daemon", config="CONTAINER_APP_CMD=true\n")
        sidecar, main = [c for c in calls if c.startswith("run ")]
        # A directory that is not wiped on reboot, mounted whole so a restarted sidecar's new
        # socket is the one the container sees.
        state = self.repo / ".container-state" / "nix-proxy"
        self.assertTrue(state.is_dir())
        self.assertIn(f"-v {state}:/proxy", sidecar)
        self.assertIn(f"-v {state}:/nix/var/nix/daemon-socket ", main + " ")
        # No trap removing the sidecar when the script exits.
        self.assertEqual(calls[-1], main, calls)  # nothing removes the sidecar after the main run

    def test_daemon_replaces_an_earlier_one(self):
        p, calls = self.sandbox("daemon", config="CONTAINER_APP_CMD=true\n")
        self.assertIn("rm -f app-dev", calls)
        self.assertIn("rm -f app-dev-nix", calls)
        self.assertLess(calls.index("rm -f app-dev"), [i for i, c in enumerate(calls) if c.startswith("run ") and "--name app-dev " in c][0])

    def test_daemon_takes_a_command_over_the_app_command(self):
        p, calls = self.sandbox("daemon", "dfs-web", "--port", "9", config="CONTAINER_APP_CMD=true\n")
        self.assertTrue(calls[-1].endswith("-- dfs-web --port 9"), calls[-1])

    def test_daemon_without_a_command_or_app_command_refuses(self):
        p, calls = self.sandbox("daemon")
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("needs a command", p.stderr)
        self.assertEqual([c for c in calls if c.startswith("run ")], [])

    def test_a_failed_start_removes_what_it_started(self):
        p, calls = self.sandbox("daemon", config="CONTAINER_APP_CMD=true\n", fail="--name app-dev ")
        self.assertNotEqual(p.returncode, 0)
        self.assertEqual(calls[-1], "rm -f app-dev app-dev-nix")

    def test_a_sidecar_that_never_makes_its_socket_is_removed(self):
        p, calls = self.sandbox("daemon", config="CONTAINER_APP_CMD=true\n", extra={"ENGINE_NO_SOCKET": "1"})
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("did not come up", p.stderr)
        self.assertEqual(calls[-1], "rm -f app-dev app-dev-nix")

    def test_a_bad_ollama_socket_removes_the_sidecar_already_started(self):
        p, calls = self.sandbox("daemon", config="CONTAINER_APP_CMD=true\n",
                                extra={"OLLAMA_SOCKET": str(self.tmp / "no-such.sock")})
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("is not a unix socket", p.stderr)
        self.assertEqual(len([c for c in calls if c.startswith("run ")]), 1, calls)  # only the sidecar
        self.assertEqual(calls[-1], "rm -f app-dev app-dev-nix")

    def test_stop_removes_both_containers(self):
        (self.repo / ".container-state" / "nix-proxy").mkdir(parents=True)
        p, calls = self.sandbox("stop")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(calls, ["rm -f app-dev app-dev-nix"])
        self.assertFalse((self.repo / ".container-state" / "nix-proxy").exists())

    def test_the_ordinary_modes_stay_throwaway(self):
        p, calls = self.sandbox("run", "true")
        runs = [c for c in calls if c.startswith("run ")]
        self.assertEqual(len(runs), 2, calls)
        for run in runs:
            self.assertIn("--rm", run.split())
            self.assertNotIn("--restart", run)

    def main_run(self, **kw):
        p, calls = self.sandbox("run", "true", **kw)
        self.assertEqual(p.returncode, 0, p.stderr)
        return [c for c in calls if c.startswith("run ")][1]

    def test_the_home_is_a_directory_of_the_state_dir_that_outlives_the_run(self):
        main = self.main_run()
        state = self.repo / ".container-state"
        self.assertIn(f"-v {state}/home:/home/agent", main)
        self.assertNotIn("--tmpfs /home/agent", main)
        # The directories that others are mounted under are the host user's, not the engine's.
        for d in (".cache", ".config", ".local/share"):
            self.assertTrue((state / "home" / d).is_dir(), d)
        # The nested mounts still go on top of it.
        self.assertIn(f"-v {state}/nix-cache:/home/agent/.cache/nix", main)

    def main_of(self, calls):
        return [c for c in calls if c.startswith("run ")][-1]

    def names(self, calls):
        return [re.search(r"--name (\S+)", c).group(1) for c in calls if c.startswith("run ")]

    def test_a_run_takes_the_first_name_and_log_when_nothing_else_is_running(self):
        p, calls = self.sandbox("run", "true")
        self.assertEqual(self.names(calls), ["app-dev-nix", "app-dev"])
        self.assertIn("-e CONTAINER_APP_LOG_NAME=app.log", self.main_of(calls))

    def test_a_second_run_at_the_same_time_gets_a_name_of_its_own(self):
        # The first run is a live process holding slot 1. It reads a line from a pipe, so it is
        # still running while the second starts.
        hold = subprocess.Popen(["bash", "-c", HOLD, "sandbox", str(self.repo / ".container-state" / "slots" / "1")],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        try:
            self.assertEqual(hold.stdout.readline().strip(), "held")
            p, calls = self.sandbox("run", "true")
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertEqual(self.names(calls), ["app-dev-2-nix", "app-dev-2"])
            self.assertIn("-e CONTAINER_APP_LOG_NAME=app-2.log", self.main_of(calls))
            self.assertIn("app-dev is in use: this one is app-dev-2", p.stderr)
        finally:
            hold.communicate("\n")
        # The first run has ended, and its slot is free again.
        p, calls = self.sandbox("run", "true")
        self.assertEqual(self.names(calls), ["app-dev-nix", "app-dev"])

    def test_a_name_the_engine_already_has_is_skipped(self):
        p, calls = self.sandbox("run", "true", extra={"ENGINE_HAVE": "app-dev app-dev-2-nix"})
        self.assertEqual(self.names(calls), ["app-dev-3-nix", "app-dev-3"])
        self.assertIn("-e CONTAINER_APP_LOG_NAME=app-3.log", self.main_of(calls))

    def test_a_named_container_has_a_log_of_its_own(self):
        p, calls = self.sandbox("run", "true", config="CONTAINER_NAME=mine\n")
        self.assertIn("-e CONTAINER_APP_LOG_NAME=app-mine.log", self.main_of(calls))

    def test_without_flock_a_run_asks_only_the_engine_for_a_slot(self):
        hold = subprocess.Popen(["bash", "-c", HOLD, "sandbox", str(self.repo / ".container-state" / "slots" / "1")],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        try:
            self.assertEqual(hold.stdout.readline().strip(), "held")
            # The held lock is not looked at, so slot 1 is taken unless the engine has it.
            p, calls = self.sandbox("run", "true", extra={"NO_FLOCK": "1"})
            self.assertEqual(self.names(calls), ["app-dev-nix", "app-dev"])
            p, calls = self.sandbox("run", "true", extra={"NO_FLOCK": "1", "ENGINE_HAVE": "app-dev"})
            self.assertEqual(self.names(calls), ["app-dev-2-nix", "app-dev-2"])
        finally:
            hold.communicate("\n")

    def test_without_flock_a_daemon_replaces_and_the_own_store_fills_with_no_lock(self):
        hold = subprocess.Popen(["bash", "-c", HOLD, "sandbox", str(self.repo / ".container-state" / "slots" / "1")],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        try:
            self.assertEqual(hold.stdout.readline().strip(), "held")
            p, calls = self.sandbox("daemon", config="CONTAINER_APP_CMD=true\n",
                                    extra={"NO_FLOCK": "1", "NO_HOST_NIX": "1"})
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertTrue(any("/seed" in c for c in calls), calls)       # it filled the store
            self.assertFalse((self.repo / ".container-state" / "nix.lock").exists())
        finally:
            hold.communicate("\n")

    def test_a_named_container_is_used_as_given(self):
        p, calls = self.sandbox("run", "true", config="CONTAINER_NAME=mine\n", extra={"ENGINE_HAVE": "mine"})
        self.assertEqual(self.names(calls), ["mine-nix", "mine"])
        self.assertFalse(any(c.startswith("container inspect") for c in calls), calls)

    def test_a_daemon_keeps_the_repos_name_and_asks_for_no_slot(self):
        p, calls = self.sandbox("daemon", config="CONTAINER_APP_CMD=true\n", extra={"ENGINE_HAVE": "app-dev"})
        self.assertEqual(self.names(calls), ["app-dev-nix", "app-dev"])
        self.assertFalse((self.repo / ".container-state" / "slots").exists())

    def test_a_daemon_is_refused_while_a_run_holds_its_name_and_removes_nothing(self):
        hold = subprocess.Popen(["bash", "-c", HOLD, "sandbox", str(self.repo / ".container-state" / "slots" / "1")],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        try:
            self.assertEqual(hold.stdout.readline().strip(), "held")
            p, calls = self.sandbox("daemon", config="CONTAINER_APP_CMD=true\n", extra={"ENGINE_HAVE": "app-dev"})
            self.assertNotEqual(p.returncode, 0)
            self.assertIn("app-dev is a throwaway run that is still going", p.stderr)
            self.assertEqual([c for c in calls if not c.startswith("container inspect")], [], calls)
            # A name set by hand is not a slot: the daemon goes ahead under it.
            p, calls = self.sandbox("daemon", config="CONTAINER_APP_CMD=true\nCONTAINER_NAME=mine\n")
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertIn("rm -f mine", calls)
        finally:
            hold.communicate("\n")

    def test_stop_is_refused_while_a_run_holds_the_name_and_removes_nothing(self):
        hold = subprocess.Popen(["bash", "-c", HOLD, "sandbox", str(self.repo / ".container-state" / "slots" / "1")],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        try:
            self.assertEqual(hold.stdout.readline().strip(), "held")
            p, calls = self.sandbox("stop")
            self.assertNotEqual(p.returncode, 0)
            self.assertIn("sandbox stop: app-dev is a throwaway run that is still going", p.stderr)
            self.assertEqual(calls, [], calls)
            # A name set by hand is no slot: stop removes it.
            p, calls = self.sandbox("stop", config="CONTAINER_NAME=mine\n")
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertEqual(calls, ["rm -f mine mine-nix"])
        finally:
            hold.communicate("\n")

    def test_a_daemon_replaces_an_earlier_one_when_no_run_holds_the_name(self):
        # The slot's file is left over from an earlier run that has ended: nobody holds its lock.
        slot = self.repo / ".container-state" / "slots" / "1"
        slot.parent.mkdir(parents=True)
        slot.touch()
        p, calls = self.sandbox("daemon", config="CONTAINER_APP_CMD=true\n", extra={"ENGINE_HAVE": "app-dev"})
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("rm -f app-dev", calls)
        self.assertEqual(self.names(calls), ["app-dev-nix", "app-dev"])
        # It let the lock go: a run can still take the slot.
        p, calls = self.sandbox("run", "true")
        self.assertEqual(self.names(calls), ["app-dev-nix", "app-dev"])

    def test_a_run_beside_a_daemon_does_not_take_its_name(self):
        p, calls = self.sandbox("run", "true", extra={"ENGINE_HAVE": "app-dev app-dev-nix"})
        self.assertEqual(self.names(calls), ["app-dev-2-nix", "app-dev-2"])

    def test_a_later_run_lets_the_engine_choose_the_host_port(self):
        p, calls = self.sandbox("run", "true", config="CONTAINER_PORTS=8006 8080:80\n",
                                extra={"ENGINE_HAVE": "app-dev"})
        main = self.main_of(calls)
        self.assertEqual(re.findall(r"(?<= -p )\S+(?= -)", main), ["8006", "8080:80"], main)
        self.assertIn("docker port app-dev-2", p.stderr)  # said once, how to ask for them

    def test_the_first_run_keeps_the_host_port(self):
        p, calls = self.sandbox("run", "true", config="CONTAINER_PORTS=8006\n")
        self.assertEqual(re.findall(r"(?<= -p )\S+(?= -)", self.main_of(calls)), ["8006:8006"])
        self.assertNotIn("docker port", p.stderr)

    def test_the_home_is_home_agent_whatever_the_repo_is_called(self):
        main = self.main_run()
        self.assertIn("-e HOME=/home/agent ", main)
        self.assertIn("-e XDG_CACHE_HOME=/home/agent/.cache", main)
        other = self.tmp / "other-repo"
        other.mkdir()
        self.repo = other
        self.assertIn("-e HOME=/home/agent ", self.main_run())

    def test_the_home_is_throwaway_again_when_asked(self):
        main = self.main_run(extra={"CONTAINER_HOME_PERSIST": "0"})
        self.assertIn("--tmpfs /home/agent:", main)
        self.assertIn("--tmpfs /home/agent/.cache:", main)
        self.assertNotIn(".container-state/home", main)

    def test_gpu_indices_become_cdi_devices_on_the_container_alone(self):
        p, calls = self.sandbox("run", "true", extra={"CONTAINER_GPU": "0 2"})
        self.assertEqual(p.returncode, 0, p.stderr)
        sidecar, main = [c for c in calls if c.startswith("run ")]
        self.assertIn("--device nvidia.com/gpu=0 --device nvidia.com/gpu=2", main)
        self.assertNotIn("--device", sidecar)

    def test_gpu_can_come_from_the_repo_config(self):
        p, calls = self.sandbox("run", "true", config="CONTAINER_GPU=1\n")
        main = [c for c in calls if c.startswith("run ")][1]
        self.assertIn("--device nvidia.com/gpu=1", main)

    def test_no_gpu_means_no_device(self):
        p, calls = self.sandbox("run", "true")
        for run in [c for c in calls if c.startswith("run ")]:
            self.assertNotIn("--device", run)

    def test_a_bad_gpu_is_refused_before_the_container_starts(self):
        p, calls = self.sandbox("run", "true", extra={"CONTAINER_GPU": "0,1"})
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("CONTAINER_GPU takes GPU indices", p.stderr)
        self.assertEqual(len([c for c in calls if c.startswith("run ")]), 1, calls)  # only the sidecar


class OwnStore(Base):
    """A host with no nix: the container's /nix is a store of its own under the state dir."""

    def own(self, *args, **kw):
        kw.setdefault("extra", {})["NO_HOST_NIX"] = "1"
        return self.sandbox(*args, **kw)

    def test_a_host_with_nix_keeps_the_host_store_and_a_sidecar(self):
        p, calls = self.sandbox("run", "true")
        main = [c for c in calls if c.startswith("run ")][1]
        self.assertIn("-v /nix/store:/nix/store:ro", main)
        self.assertNotIn("NIX_REMOTE", main)
        self.assertNotIn("no running nix daemon", p.stderr)

    def test_a_host_without_nix_seeds_a_store_then_runs_with_it_and_no_sidecar(self):
        p, calls = self.own("run", "true")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("no running nix daemon", p.stderr)
        seed, main = [c for c in calls if c.startswith("run ")]
        state = self.repo / ".container-state"
        self.assertIn(f"-v {state}/nix:/seed nixos/nix:2.35.4 sh -c cp -a /nix/. /seed/ && touch /seed/.seeded", seed)
        self.assertIn(f"--user {os.getuid()}:{os.getgid()}", seed)
        self.assertIn("--network none", seed)
        self.assertIn(f"-v {state}/nix:/nix ", main + " ")
        for host_only in ("/nix/store:/nix/store", "/host-nix-bin", "daemon-socket", "app-dev-nix", "host-ca-bundle"):
            self.assertNotIn(host_only, main)
        self.assertIn("-e NIX_REMOTE=local", main)
        self.assertIn("sandbox = false", main)
        self.assertIn(":/bin:/nix/var/nix/profiles/default/bin ", main)   # last: the image's own tools come first
        self.assertIn("NIX_SSL_CERT_FILE=/nix/var/nix/profiles/default/etc/ssl/certs/ca-bundle.crt", main)
        self.assertIn("--rm", main.split())
        self.assertTrue(main.endswith("-- true"), main)

    def test_the_seed_image_can_be_named(self):
        p, calls = self.own("run", "true", extra={"CONTAINER_NIX_IMAGE": "example/nix:1"})
        self.assertIn("example/nix:1 sh -c", [c for c in calls if c.startswith("run ")][0])

    def test_a_store_that_is_seeded_is_not_seeded_again(self):
        nix = self.repo / ".container-state" / "nix"
        nix.mkdir(parents=True)
        (nix / ".seeded").touch()
        p, calls = self.own("run", "true")
        self.assertEqual(len([c for c in calls if c.startswith("run ")]), 1, calls)   # only the container

    def test_a_run_waits_for_a_fill_already_going_and_does_not_start_another(self):
        state = self.repo / ".container-state"
        hold = subprocess.Popen(["bash", "-c", HOLD, "sandbox", str(state / "nix.lock")],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        try:
            self.assertEqual(hold.stdout.readline().strip(), "held")
            (self.repo / ".container.env").write_text("")
            self.log.write_text("")
            env = {k: v for k, v in os.environ.items() if not k.startswith("CONTAINER_")}
            env.update(SANDBOX=str(HERE / "sandbox.sh"), ENGINE_LOG=str(self.log), CONTAINER_REPO=str(self.repo),
                       CONTAINER_ENGINE="docker", NO_HOST_NIX="1")
            second = subprocess.Popen(["bash", "-c", DRIVER, "sandbox", "run", "true"], env=env, text=True,
                                      stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL)
            with self.assertRaises(subprocess.TimeoutExpired):
                second.wait(timeout=1)             # held at the lock: it has started nothing
            self.assertFalse(any(c.startswith("run ") for c in self.log.read_text().splitlines()))
            # The first run finishes its fill, then lets go.
            nix = state / "nix"
            nix.mkdir(parents=True)
            (nix / ".seeded").touch()
            hold.communicate("\n")
            out, err = second.communicate(timeout=30)
        finally:
            hold.kill()
            hold.stdout.close()
        self.assertEqual(second.returncode, 0, err)
        calls = self.log.read_text().splitlines()
        self.assertFalse(any("/seed" in c for c in calls), calls)            # it did not fill again
        self.assertEqual(len([c for c in calls if c.startswith("run ")]), 1, calls)

    def test_a_fill_takes_the_lock_and_gives_it_back(self):
        p, calls = self.own("run", "true")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertTrue((self.repo / ".container-state" / "nix.lock").exists())
        # The lock is free again once the run has ended.
        subprocess.run(["flock", "-n", str(self.repo / ".container-state" / "nix.lock"), "true"], check=True)

    def test_a_cut_short_seed_is_thrown_away_and_made_again(self):
        nix = self.repo / ".container-state" / "nix"
        (nix / "store" / "dir").mkdir(parents=True)
        (nix / "store" / "dir" / "f").touch()
        (nix / "store" / "dir").chmod(0o555)   # as a store's directories are
        p, calls = self.own("run", "true")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(len([c for c in calls if c.startswith("run ")]), 2, calls)
        self.assertEqual(list(nix.iterdir()), [])

    def test_a_failed_seed_stops_before_the_container(self):
        p, calls = self.own("run", "true", fail="/seed")
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("could not fill", p.stderr)
        self.assertEqual(len([c for c in calls if c.startswith("run ")]), 1, calls)

    def test_own_can_be_asked_for_where_the_host_has_nix(self):
        p, calls = self.sandbox("run", "true", extra={"CONTAINER_NIX": "own"})
        self.assertNotIn("no running nix daemon", p.stderr)   # asked for, not fallen back to
        self.assertEqual(len([c for c in calls if c.startswith("run ")]), 2, calls)
        self.assertIn("-e NIX_REMOTE=local", calls[-1])

    def test_a_bad_nix_setting_is_refused_before_anything_starts(self):
        p, calls = self.sandbox("run", "true", extra={"CONTAINER_NIX": "maybe"})
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("CONTAINER_NIX takes host, own or auto", p.stderr)
        self.assertEqual(calls, [])

    def test_the_daemon_runs_alone_and_restarts_without_a_sidecar(self):
        p, calls = self.own("daemon", config="CONTAINER_APP_CMD=true\n")
        self.assertEqual(p.returncode, 0, p.stderr)
        seed, main = [c for c in calls if c.startswith("run ")]
        self.assertIn("--rm", seed.split())          # the seed is a throwaway, the daemon is not
        self.assertIn("--restart unless-stopped", main)
        self.assertNotIn("--rm", main.split())
        self.assertFalse((self.repo / ".container-state" / "nix-proxy").exists())


if __name__ == "__main__":
    unittest.main()
