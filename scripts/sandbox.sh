#!/usr/bin/env bash

# Run any app (or agent) in a throwaway container against the current repo,
# alongside a Claude Code session running on the host.
#
# The container gets nix, so `nix develop` and flakes work inside it. The repo is
# bind mounted, so edits made on the host are visible immediately. Where that nix
# comes from depends on the host (CONTAINER_NIX):
#
#   host  The host's nix store and nix daemon, exactly as on the host. The daemon is
#         reached through a proxy sidecar, never directly. The container runs as the
#         host user, whom the host daemon may trust, and a trusted nix user is
#         root-equivalent (unsigned store paths, `--option sandbox false`, arbitrary
#         substituters). The sidecar runs `nix daemon --force-untrusted`: it serves
#         the container as an untrusted client and forwards only what that allows to
#         the host daemon. The real socket is mounted into the sidecar alone.
#   own   For a host with no nix (or no running nix daemon): a store of the sandbox's
#         own, <repo>/.container-state/nix, mounted as the container's /nix and used
#         single-user, by the host user, with no daemon and no sidecar. The first run
#         fills it from the CONTAINER_NIX_IMAGE image (a few hundred MB, once);
#         after that it only grows, as nix fetches (from cache.nixos.org, so the
#         container needs the network). It is the host's own and shares nothing with
#         the host's store: delete the directory to start it over. The host needs
#         only the container engine.
#
# Which one is `auto` (the default): host when the host has `nix` on PATH and its
# daemon socket, else own.
#
# The agent modes (and shell) start the app in the background first, so the
# agent works against a running backend. A repo declares how in a .container.env
# file at its root (see below); CONTAINER_APP_CMD overrides it ad hoc.
#
# Usage:
#   sandbox shell                  App in background, interactive bash
#   sandbox claude [args...]       App in background, then claude
#   sandbox codex [args...]        App in background, then codex
#   sandbox gemini [args...]       App in background, then gemini
#   sandbox kiro [args...]         App in background, then kiro-cli
#   sandbox opencode [args...]     App in background, then opencode
#   sandbox app                    Just the app, in the foreground
#   sandbox exec <command> [args]  App in background, then any command
#   sandbox run <command> [args]   Any command, app NOT started
#   sandbox daemon [command args]  Detached, and back after a reboot (see below)
#   sandbox stop                   Remove the daemon and its nix sidecar
#
# Daemon mode runs the command (default: the app command, as the container's main
# process) in a detached container with `--restart unless-stopped`, and the nix proxy
# sidecar the same way, so the engine starts both again when it starts at boot. That
# needs the engine itself enabled at boot (`systemctl enable docker`; rootless podman
# also needs podman-restart.service). Running it again replaces the daemon; `sandbox
# stop` removes it for good, as does `docker stop` (a stopped container is not
# restarted). Its output is `docker logs <name>`; nothing else of it is kept, as with
# any mode, and there is no terminal, so only `daemon` is detached: shell, the agent
# modes, exec, run and app stay throwaway. The command is the main process, so
# CONTAINER_START_APP's background app is not started.
# The store paths it runs from (nix, the tool's commands) must survive garbage
# collection, or the restart fails.
#
# More than one run from the same repo at once is fine. A throwaway run takes the first
# free slot: the first is the container <repo>-dev (sidecar <repo>-dev-nix, app log
# app.log), the next <repo>-dev-2 (<repo>-dev-2-nix, app-2.log), and so on. A slot is held
# for as long as its run is. A daemon takes the first by name, so `sandbox daemon` while a
# throwaway run holds the first is refused, and so is `sandbox stop` (either would remove
# that run): stop the run, or set CONTAINER_NAME. Without `flock` the daemon cannot tell a
# run from an earlier daemon and replaces what has the name. The other order is fine: a run
# takes the next slot.
# Naming the container (CONTAINER_NAME) turns this off: the name is used as given, so a
# second run with it is refused by the engine, and its app log is app-<name>.log.
# The first run has the host's published ports. For a later one, a bare port in
# CONTAINER_PORTS ("8006") gets a host port chosen by the engine (`docker port <name>`
# shows it), and a host:container pair ("8080:80") is used as given.
# Runs in the own nix mode share one store, which is as safe to use at once as nix makes
# it: tested only with several nix processes on a local disk, not on a network drive.
# Runs also share the home (<repo>/.container-state/home) and the nix cache under it: shell
# history and sqlite caches take several writers, but a file one tool rewrites whole (a
# config or session file) is last-writer-wins, as for two terminals. Not tried with two
# containers. CONTAINER_HOME_PERSIST=0 gives each run a home of its own.
#
# Environment:
#   CONTAINER_ENGINE   docker|podman                     (default: docker)
#   CONTAINER_IMAGE    base image                        (default: ubuntu:24.04)
#   CONTAINER_NIX      host|own|auto: where the container's nix comes from, see above (default: auto)
#   CONTAINER_NIX_IMAGE  image whose /nix seeds the own store, once: it must hold nix,
#                      its profile at /nix/var/nix/profiles/default, and coreutils
#                      (default: nixos/nix:2.35.4)
#   CONTAINER_REPO     repo root to mount                (default: git toplevel of cwd)
#   CONTAINER_NAME     container name, as given          (default: <repo>-dev[-N])
#   CONTAINER_CONFIG   repo config file to read          (default: <repo>/.container.env)
#   CONTAINER_APP_CMD  how to start the app, run via bash -lc. Defaults to
#                      ./scripts/start-dev.sh when that exists in the repo;
#                      if neither is set, no app is started.
#   CONTAINER_APP_READY_PORT  wait for this port to accept connections before
#                      handing over to the agent
#   CONTAINER_APP_READY_TIMEOUT  seconds to wait for that port (default: 300)
#   CONTAINER_PORTS    ports to publish, e.g. "8006 5432" or "8080:80"
#   CONTAINER_MOUNTS   extra mounts, e.g. "/dev/ttyUSB0:/dev/ttyUSB0"
#   CONTAINER_ENV      extra env vars, e.g. "FOO=bar BAZ=qux"
#                      (DFS_WEB_HOST=0.0.0.0 is always set inside, so the web page is reachable
#                      through a published port: CONTAINER_PORTS=8765. It has no login.)
#   CONTAINER_PATH_PREFIX  prepended to the container's PATH, e.g. a store path's
#                      directory of `dfs-<name>` links (the flake's `sandbox` puts the tool's commands there)
#   TERM COLORTERM COLORFGBG NO_COLOR DFS_THEME  passed through when set, so a screen
#                      looks as it does outside the container
#   CONTAINER_GPU      NVIDIA GPUs to pass in, by index: "0", or "0 1" for two. Each is
#                      given to the engine as `--device nvidia.com/gpu=<index>` (a CDI
#                      device, so the host needs the NVIDIA Container Toolkit's CDI spec,
#                      `nvidia-ctk cdi generate`; "all" gives every GPU). Default: none.
#   CONTAINER_HOME     the home inside the container       (default: /home/agent)
#   CONTAINER_HOME_PERSIST  1: the home is <repo>/.container-state/home, so history, logs and
#                      caches are there in the next run; 0: a fresh tmpfs each run (default: 1)
#   CONTAINER_SHM_SIZE                                   (default: 1g)
#   CONTAINER_APPARMOR_MODE  default|unconfined          (default: default)
#   KIRO_API_KEY       passed through when set, so kiro-cli runs headless without
#                      a login (otherwise: `kiro-cli login --use-device-flow` once,
#                      on the host or in `sandbox kiro`)
#   opencode           reads its model, provider and endpoint from ~/.config/opencode/
#                      and its login from ~/.local/share/opencode/auth.json; both are
#                      mounted when they exist. A provider key that config reads as
#                      {env:NAME} goes in through CONTAINER_ENV. OPENCODE_CONFIG and
#                      OPENCODE_CONFIG_CONTENT are passed through by name when set.
#                      An endpoint on the host's own localhost is not reachable from
#                      the container — unless it is given by socket:
#   OLLAMA_SOCKET      a unix socket on the host that reaches ollama, e.g. made with
#                        socat UNIX-LISTEN:$XDG_RUNTIME_DIR/ollama.sock,fork,mode=600 TCP:127.0.0.1:11434
#                      It is mounted as /run/ollama.sock, and the container listens on its
#                      own 127.0.0.1:11434 (CONTAINER_OLLAMA_PORT) and forwards to it, so
#                      a config that says http://127.0.0.1:11434/v1 works here and on the
#                      host. Nothing else of the host's network is reachable. Restart the
#                      sandbox if you restart that socat: the mount follows the old file.
#
# Example — put this in <repo>/.container.env:
#   CONTAINER_APP_CMD=scripts/start-dev.sh
#   CONTAINER_PORTS=8006
#   CONTAINER_APP_READY_PORT=8006
# then `sandbox claude` from the repo runs claude with the app already up.
#
# The app's output goes to $HOME/app.log inside the container (app-N.log for a run that is
# not the first, app-<name>.log when CONTAINER_NAME is set, see below). In these modes it has
# no terminal (no stdin, no controlling tty, PC_DISABLE_TUI=1 for process-compose),
# because the agent or shell owns it; `app` mode runs it in the foreground, with one.

set -euo pipefail

# The script lives outside any repo, so the repo comes from where it is run.
repo_root() {
  if [[ -n "${CONTAINER_REPO:-}" ]]; then
    (cd "${CONTAINER_REPO}" && pwd)
  elif git rev-parse --show-toplevel >/dev/null 2>&1; then
    git rev-parse --show-toplevel
  else
    pwd
  fi
}

REPO_ROOT="$(repo_root)"
REPO_NAME="$(basename "${REPO_ROOT}")"

# A repo declares its dev setup in .container.env at its root: KEY=value lines
# using the CONTAINER_* names below (e.g. CONTAINER_APP_CMD=scripts/start-dev.sh,
# CONTAINER_PORTS=8006). It is read, not sourced, so it can't run code and
# values need no quoting. Precedence: a value already in the environment wins
# over the file, which wins over the built-in defaults.
CONTAINER_CONFIG="${CONTAINER_CONFIG:-${REPO_ROOT}/.container.env}"
if [[ -f "${CONTAINER_CONFIG}" ]]; then
  while IFS= read -r line || [[ -n "${line}" ]]; do
    line="${line%$'\r'}"
    [[ -z "${line}" || "${line}" == '#'* ]] && continue
    [[ "${line}" == *=* ]] || continue
    key="${line%%=*}"
    key="${key//[[:space:]]/}"
    [[ "${key}" == CONTAINER_* ]] || continue
    # Only apply if the caller didn't already set it in the environment.
    [[ -n "${!key+set}" ]] && continue
    printf -v "${key}" '%s' "${line#*=}"
    export "${key}"
  done < "${CONTAINER_CONFIG}"
fi

CONTAINER_ENGINE="${CONTAINER_ENGINE:-docker}"
CONTAINER_IMAGE="${CONTAINER_IMAGE:-ubuntu:24.04}"
CONTAINER_NIX="${CONTAINER_NIX:-auto}"
CONTAINER_NIX_IMAGE="${CONTAINER_NIX_IMAGE:-nixos/nix:2.35.4}"
# host or own, once resolve_nix_mode has run.
NIX_MODE=""
CONTAINER_SHM_SIZE="${CONTAINER_SHM_SIZE:-1g}"
CONTAINER_APPARMOR_MODE="${CONTAINER_APPARMOR_MODE:-default}"
CONTAINER_PORTS="${CONTAINER_PORTS:-}"
CONTAINER_MOUNTS="${CONTAINER_MOUNTS:-}"
CONTAINER_ENV="${CONTAINER_ENV:-}"
CONTAINER_GPU="${CONTAINER_GPU:-}"
CONTAINER_PATH_PREFIX="${CONTAINER_PATH_PREFIX:-}"
CONTAINER_APP_CMD="${CONTAINER_APP_CMD:-}"
CONTAINER_APP_READY_PORT="${CONTAINER_APP_READY_PORT:-}"
CONTAINER_APP_READY_TIMEOUT="${CONTAINER_APP_READY_TIMEOUT:-300}"
# Set by the modes that want the app running alongside them.
CONTAINER_START_APP=0
# Set by `daemon`: detached, restarted by the engine, outliving this script.
CONTAINER_DAEMON=0

# 1 when the caller (environment or .container.env) named the container: it is then used as
# given. Otherwise a throwaway run takes the first free slot, see claim_slot.
CONTAINER_NAME_SET=0
[[ -n "${CONTAINER_NAME:-}" ]] && CONTAINER_NAME_SET=1
CONTAINER_NAME="${CONTAINER_NAME:-${REPO_NAME}-dev}"
# The app's log, in the home. Slot 2 and up each have a log of their own.
CONTAINER_APP_LOG_NAME="app.log"
# A name given by hand is no slot, and two runs sharing a home must not share a log.
[[ "${CONTAINER_NAME_SET}" == "1" ]] && CONTAINER_APP_LOG_NAME="app-${CONTAINER_NAME}.log"
# The slot this run holds, see claim_slot. 1 is the repo's own name.
CONTAINER_SLOT=1
CONTAINER_HOME="${CONTAINER_HOME:-/home/agent}"
# 1: the home is .container-state/home, kept between runs. 0: a fresh tmpfs each run.
CONTAINER_HOME_PERSIST="${CONTAINER_HOME_PERSIST:-1}"
CONTAINER_WORKDIR="/workspace/${REPO_NAME}"
CONTAINER_STATE_DIR="${REPO_ROOT}/.container-state"

# If nothing named an app command, fall back to a conventional dev script.
if [[ -z "${CONTAINER_APP_CMD}" && -x "${REPO_ROOT}/scripts/start-dev.sh" ]]; then
  CONTAINER_APP_CMD="scripts/start-dev.sh"
fi

host_nix_bin_dir() {
  dirname "$(command -v nix)"
}

# Whether the host can lend the container its nix: a client, and a daemon to talk to.
host_has_nix() {
  command -v nix >/dev/null 2>&1 && [[ -S /nix/var/nix/daemon-socket/socket ]]
}

resolve_nix_mode() {
  case "${CONTAINER_NIX}" in
    host|own) NIX_MODE="${CONTAINER_NIX}" ;;
    auto)
      if host_has_nix; then
        NIX_MODE=host
      else
        NIX_MODE=own
        echo "[container] the host has no running nix daemon (no nix client, or a single-user install): using the sandbox's own nix store, ${CONTAINER_STATE_DIR}/nix" >&2
      fi
      ;;
    *)
      echo "CONTAINER_NIX takes host, own or auto, not \"${CONTAINER_NIX}\"" >&2
      exit 1
      ;;
  esac
}

host_ca_bundle() {
  local candidate
  for candidate in \
    /etc/ssl/certs/ca-bundle.crt \
    /etc/ssl/certs/ca-certificates.crt \
    /etc/pki/tls/certs/ca-bundle.crt
  do
    if [[ -f "${candidate}" ]]; then
      printf '%s\n' "${candidate}"
      return
    fi
  done
  echo "Host CA bundle not found in expected locations" >&2
  exit 1
}

host_locale_archive() {
  local candidate
  for candidate in \
    /run/current-system/sw/lib/locale/locale-archive \
    /usr/lib/locale/locale-archive \
    /lib/locale/locale-archive
  do
    if [[ -f "${candidate}" ]]; then
      printf '%s\n' "${candidate}"
      return
    fi
  done
  echo "Host locale archive not found in expected locations" >&2
  exit 1
}

require_prereqs() {
  [[ "$(uname -s)" == "Linux" ]] || { echo "This container workflow is Linux-only" >&2; exit 1; }
  command -v "${CONTAINER_ENGINE}" >/dev/null 2>&1 || { echo "${CONTAINER_ENGINE} not found" >&2; exit 1; }
  if [[ "${NIX_MODE}" == "host" ]]; then
    command -v nix >/dev/null 2>&1 || { echo "Host nix client not found on PATH (CONTAINER_NIX=own runs without it)" >&2; exit 1; }
    [[ -S /nix/var/nix/daemon-socket/socket ]] || { echo "Nix daemon socket not found at /nix/var/nix/daemon-socket/socket (CONTAINER_NIX=own runs without it)" >&2; exit 1; }
  fi
  mkdir -p "${CONTAINER_STATE_DIR}/nix-cache"
}

# The own store: <state>/nix, filled once from CONTAINER_NIX_IMAGE's /nix by the host
# user, so that it is theirs to write (nix runs single-user on it, as them). The marker
# is written last, so a copy that was cut short is thrown away and made again. The
# store's directories are read-only, hence the chmod before the rm.
seed_own_store() {
  local dir="${CONTAINER_STATE_DIR}/nix" fd=""
  [[ -f "${dir}/.seeded" ]] && return
  # One fill at a time: a second run started meanwhile waits here, then finds the marker.
  # Without the lock it would see no marker, throw the half-made store away and start over.
  # (No flock, no lock: the same hazard as before.)
  if command -v flock >/dev/null 2>&1; then
    mkdir -p "${CONTAINER_STATE_DIR}"
    exec {fd}>"${CONTAINER_STATE_DIR}/nix.lock"
    flock "${fd}"
    if [[ -f "${dir}/.seeded" ]]; then
      exec {fd}>&-
      return
    fi
  fi
  echo "[container] filling ${dir} from ${CONTAINER_NIX_IMAGE} (once)..." >&2
  if [[ -e "${dir}" ]]; then
    chmod -R u+w "${dir}" 2>/dev/null || true
    rm -rf "${dir}"
  fi
  mkdir -p "${dir}"
  "${CONTAINER_ENGINE}" run --rm \
    --user "$(id -u):$(id -g)" \
    --read-only \
    --cap-drop ALL \
    --security-opt no-new-privileges \
    --network none \
    -v "${dir}:/seed" \
    "${CONTAINER_NIX_IMAGE}" \
    sh -c 'cp -a /nix/. /seed/ && touch /seed/.seeded' >&2 \
    || { echo "[container] could not fill ${dir} from ${CONTAINER_NIX_IMAGE}" >&2; exit 1; }
  [[ -z "${fd}" ]] || exec {fd}>&-
}

NIX_PROXY_NAME="${CONTAINER_NAME}-nix"
NIX_PROXY_DIR=""

# Whether the engine has a container of this name, running or not.
engine_has() {
  "${CONTAINER_ENGINE}" container inspect "$1" >/dev/null 2>&1
}

# A daemon always takes the repo's own name, <repo>-dev, and replaces what has it: an earlier
# daemon, which holds no slot lock. A throwaway run in slot 1 is not to be replaced, as that
# would kill a run that is going. So the daemon tries slot 1's lock and, if a run holds it,
# stops and says so. It lets the lock go at once: a daemon's engine processes could inherit
# it and hold it for good. A run that starts in the moment between is not seen. Without flock
# there is no telling a run from an earlier daemon, and the daemon replaces.
check_daemon_slot() {
  local verb="${1:-daemon}"
  command -v flock >/dev/null 2>&1 || return 0
  local fd lock="${CONTAINER_STATE_DIR}/slots/1"
  [[ -e "${lock}" ]] || return 0
  exec {fd}<"${lock}"
  if ! flock -n "${fd}"; then
    exec {fd}<&-
    echo "sandbox ${verb}: ${CONTAINER_NAME} is a throwaway run that is still going, and ${verb} would remove it. Stop that run, or set CONTAINER_NAME to name the daemon you mean." >&2
    exit 1
  fi
  exec {fd}<&-
}

# Lets more than one throwaway run of a repo go at once. The first free slot N is
# the run's own: slot 1 is <repo>-dev, slot N is <repo>-dev-N, and the sidecar and the
# app log follow the name. A slot is free when no other run holds its lock (a flock on
# <state>/slots/N, held until this script exits, so it is let go even if it is killed)
# and the engine has no container of that name or its sidecar's (a daemon holds
# <repo>-dev). Without flock only the engine is asked, which two runs started in the same
# instant can both pass: the engine then refuses the second one's name.
claim_slot() {
  local base="${CONTAINER_NAME}" n=1 name fd
  mkdir -p "${CONTAINER_STATE_DIR}/slots"
  while :; do
    fd=""
    name="${base}"
    [[ "${n}" -gt 1 ]] && name="${base}-${n}"
    if command -v flock >/dev/null 2>&1; then
      exec {fd}>"${CONTAINER_STATE_DIR}/slots/${n}"
      if ! flock -n "${fd}"; then
        exec {fd}>&-
        n=$((n + 1))
        continue
      fi
    fi
    if engine_has "${name}" || engine_has "${name}-nix"; then
      [[ -z "${fd}" ]] || exec {fd}>&-
      n=$((n + 1))
      continue
    fi
    break
  done
  CONTAINER_NAME="${name}"
  NIX_PROXY_NAME="${name}-nix"
  CONTAINER_SLOT="${n}"
  if [[ "${n}" -gt 1 ]]; then
    CONTAINER_APP_LOG_NAME="app-${n}.log"
    echo "[container] ${base} is in use: this one is ${name}, its app log ${CONTAINER_HOME}/${CONTAINER_APP_LOG_NAME}" >&2
  fi
}

# Starts the sidecar and sets NIX_PROXY_DIR to the host directory holding the
# socket it serves. Its own nix config is pinned empty: the host daemon trusts
# the sidecar, so any setting it carried would reach the host with that trust.
# A daemon's sidecar outlives this script and the next boot, so it gets a restart
# policy, no EXIT trap once it is running, and a directory that is not wiped on reboot.
start_nix_proxy() {
  local nix_bin_dir
  local -a lifetime=(--rm)
  nix_bin_dir="$(host_nix_bin_dir)"
  if [[ "${CONTAINER_DAEMON}" == "1" ]]; then
    NIX_PROXY_DIR="${CONTAINER_STATE_DIR}/nix-proxy"
    "${CONTAINER_ENGINE}" rm -f "${NIX_PROXY_NAME}" >/dev/null 2>&1 || true
    rm -rf "${NIX_PROXY_DIR}"
    mkdir -p -m 700 "${NIX_PROXY_DIR}"
    lifetime=(--restart unless-stopped)
    # Whatever fails from here until the daemon is running must not leave the sidecar
    # behind: with its restart policy it would come back at every boot. run_in_container
    # clears this once the main container is up.
    trap stop_daemon EXIT
  else
    NIX_PROXY_DIR="$(mktemp -d "${XDG_RUNTIME_DIR:-/tmp}/${NIX_PROXY_NAME}.XXXXXX")"
    trap stop_nix_proxy EXIT
  fi

  "${CONTAINER_ENGINE}" run -d "${lifetime[@]}" --init \
    --name "${NIX_PROXY_NAME}" \
    --user "$(id -u):$(id -g)" \
    --read-only \
    --tmpfs /tmp \
    --cap-drop ALL \
    --security-opt no-new-privileges \
    --network none \
    -e HOME=/nonexistent \
    -e NIX_CONF_DIR=/nonexistent \
    -e XDG_CONFIG_HOME=/nonexistent \
    -e XDG_CONFIG_DIRS=/nonexistent \
    -e NIX_REMOTE=unix:///host-daemon/socket \
    -e NIX_DAEMON_SOCKET_PATH=/proxy/socket \
    -v /nix/store:/nix/store:ro \
    -v "${nix_bin_dir}:/host-nix-bin:ro" \
    -v /nix/var/nix/daemon-socket/socket:/host-daemon/socket \
    -v "${NIX_PROXY_DIR}:/proxy" \
    "${CONTAINER_IMAGE}" \
    /host-nix-bin/nix daemon \
      --extra-experimental-features "nix-command daemon-trust-override" \
      --force-untrusted \
    >/dev/null

  local _
  for _ in $(seq 1 50); do
    [[ -S "${NIX_PROXY_DIR}/socket" ]] && return
    sleep 0.2
  done
  echo "[container] nix proxy sidecar did not come up; its output:" >&2
  "${CONTAINER_ENGINE}" logs "${NIX_PROXY_NAME}" >&2 || true
  exit 1
}

stop_nix_proxy() {
  "${CONTAINER_ENGINE}" rm -f "${NIX_PROXY_NAME}" >/dev/null 2>&1 || true
  [[ -n "${NIX_PROXY_DIR}" ]] && rm -rf "${NIX_PROXY_DIR}"
}

# A restarted sidecar makes its socket over the old one's file, which `nix daemon`
# unlinks first; start wipes the directory anyway, and stop removes it.
stop_daemon() {
  "${CONTAINER_ENGINE}" rm -f "${CONTAINER_NAME}" "${NIX_PROXY_NAME}" >/dev/null 2>&1 || true
  rm -rf "${CONTAINER_STATE_DIR}/nix-proxy"
}

run_in_container() {
  local ca_bundle locale_archive nix_bin_dir port mount env_pair gpu
  local -a docker_args nix_args
  local base_path="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"

  if [[ "${NIX_MODE}" == "host" ]]; then
    ca_bundle="$(host_ca_bundle)"
    locale_archive="$(host_locale_archive)"
    nix_bin_dir="$(host_nix_bin_dir)"

    start_nix_proxy

    nix_args=(
      -e LOCALE_ARCHIVE="/usr/lib/locale/locale-archive"
      -e SSL_CERT_FILE="/etc/ssl/certs/host-ca-bundle.crt"
      -e NIX_SSL_CERT_FILE="/etc/ssl/certs/host-ca-bundle.crt"
      -e PATH="${CONTAINER_PATH_PREFIX:+${CONTAINER_PATH_PREFIX}:}/host-nix-bin:${base_path}"
      -e NIX_CONFIG="experimental-features = nix-command flakes"
      -v /nix/store:/nix/store:ro
      -v "${nix_bin_dir}:/host-nix-bin:ro"
      -v "${ca_bundle}:/etc/ssl/certs/host-ca-bundle.crt:ro"
      -v "${locale_archive}:/usr/lib/locale/locale-archive:ro"
      -v "${NIX_PROXY_DIR}:/nix/var/nix/daemon-socket"
    )
  else
    seed_own_store

    # The profile's directory goes last: the image's own tools win, and nix, git and
    # the rest are found after them. No daemon: NIX_REMOTE=local is the store itself,
    # which the host user owns. Builds are not sandboxed, as no namespace can be made
    # with every capability dropped (fetching from the cache needs none).
    local own_ca="/nix/var/nix/profiles/default/etc/ssl/certs/ca-bundle.crt"
    nix_args=(
      -e SSL_CERT_FILE="${own_ca}"
      -e NIX_SSL_CERT_FILE="${own_ca}"
      -e GIT_SSL_CAINFO="${own_ca}"
      -e PATH="${CONTAINER_PATH_PREFIX:+${CONTAINER_PATH_PREFIX}:}${base_path}:/nix/var/nix/profiles/default/bin"
      -e NIX_REMOTE=local
      -e NIX_CONFIG=$'experimental-features = nix-command flakes\nsandbox = false\nbuild-users-group ='
      -v "${CONTAINER_STATE_DIR}/nix:/nix"
    )
  fi
  if [[ "${CONTAINER_DAEMON}" == "1" ]]; then
    # --rm and a restart policy do not go together: the engine would delete the
    # container when it exits instead of starting it again.
    "${CONTAINER_ENGINE}" rm -f "${CONTAINER_NAME}" >/dev/null 2>&1 || true
    docker_args=(run -d --restart unless-stopped --init)
  else
    docker_args=(run --rm --init)
    # Only ask for a TTY when there is one, so the script also works when driven
    # from a script, CI, or an agent session.
    if [[ -t 0 ]]; then
      docker_args+=(-it)
    fi
  fi

  docker_args+=(
    --name "${CONTAINER_NAME}"
    --user "$(id -u):$(id -g)"
    --workdir "${CONTAINER_WORKDIR}"
    --read-only
    --shm-size "${CONTAINER_SHM_SIZE}"
    --tmpfs /tmp
    --tmpfs /run
    --cap-drop ALL
    -e HOME="${CONTAINER_HOME}"
    -e XDG_CACHE_HOME="${CONTAINER_HOME}/.cache"
    -e XDG_CONFIG_HOME="${CONTAINER_HOME}/.config"
    -e LANG="C.UTF-8"
    -e LC_ALL="C.UTF-8"
    -e CONTAINER_START_APP="${CONTAINER_START_APP}"
    -e CONTAINER_APP_LOG_NAME="${CONTAINER_APP_LOG_NAME}"
    -e CONTAINER_APP_CMD="${CONTAINER_APP_CMD}"
    -e CONTAINER_APP_READY_PORT="${CONTAINER_APP_READY_PORT}"
    -e CONTAINER_APP_READY_TIMEOUT="${CONTAINER_APP_READY_TIMEOUT}"
    -e DFS_WEB_HOST=0.0.0.0
    -v "${REPO_ROOT}:${CONTAINER_WORKDIR}"
    -v "${CONTAINER_STATE_DIR}/nix-cache:${CONTAINER_HOME}/.cache/nix"
    ${nix_args[@]+"${nix_args[@]}"}
  )

  # The home. By default it is a directory of the repo's state dir, so shell history,
  # logs and tool caches are still there in the next run. CONTAINER_HOME_PERSIST=0 makes
  # it a fresh tmpfs each run instead. The directories that others are mounted under are
  # made here, as the host user: the engine would create them as root.
  local -a home_tmpfs=("uid=$(id -u),gid=$(id -g),mode=700")
  if [[ "${CONTAINER_HOME_PERSIST}" == "1" ]]; then
    mkdir -p "${CONTAINER_STATE_DIR}/home/.cache" "${CONTAINER_STATE_DIR}/home/.config" \
      "${CONTAINER_STATE_DIR}/home/.local/share"
    chmod 700 "${CONTAINER_STATE_DIR}/home"
    docker_args+=(-v "${CONTAINER_STATE_DIR}/home:${CONTAINER_HOME}")
  else
    docker_args+=(--tmpfs "${CONTAINER_HOME}:${home_tmpfs[0]}"
                  --tmpfs "${CONTAINER_HOME}/.cache:${home_tmpfs[0]}")
  fi

  # "8006" publishes 8006:8006; "8080:80" is passed through as given. The first run
  # of a repo has the host's port; a later one (slot 2 and up) cannot have it as well,
  # so it lets the engine choose a free host port and says how to ask for it once it is up.
  local chosen=0
  for port in ${CONTAINER_PORTS}; do
    if [[ "${port}" == *:* ]]; then
      docker_args+=(-p "${port}")
    elif [[ "${CONTAINER_SLOT}" -gt 1 ]]; then
      docker_args+=(-p "${port}")
      chosen=1
    else
      docker_args+=(-p "${port}:${port}")
    fi
  done
  if [[ "${chosen}" == "1" ]]; then
    echo "[container] the host's ports are taken by the first run, so ${CONTAINER_NAME} gets host ports the engine chooses; once it is up, see them with: ${CONTAINER_ENGINE} port ${CONTAINER_NAME}" >&2
  fi

  for mount in ${CONTAINER_MOUNTS}; do
    docker_args+=(-v "${mount}")
  done

  for env_pair in ${CONTAINER_ENV}; do
    docker_args+=(-e "${env_pair}")
  done

  # The index goes into the device name as given, so refuse anything that is not one
  # (or "all") rather than hand the engine a name it would read differently.
  for gpu in ${CONTAINER_GPU}; do
    if [[ ! "${gpu}" =~ ^([0-9]+|all)$ ]]; then
      echo "CONTAINER_GPU takes GPU indices (e.g. \"0\" or \"0 1\") or \"all\", not \"${gpu}\"" >&2
      exit 1
    fi
    docker_args+=(--device "nvidia.com/gpu=${gpu}")
  done

  # A checkout of roadmap-dfs in the home directory, when there is one. Mounting a
  # missing path would have docker create it, owned by root.
  if [[ -d "${HOME}/roadmap-dfs" ]]; then
    docker_args+=(-v "${HOME}/roadmap-dfs:/roadmap-dfs")
  fi

  # Agent config is only mounted when it exists on the host. kiro-cli keeps its
  # settings and agents in ~/.kiro.
  local cfg
  for cfg in .codex .claude .claude.json .gemini .kiro; do
    if [[ -e "${HOME}/${cfg}" ]]; then
      docker_args+=(-v "${HOME}/${cfg}:${CONTAINER_HOME}/${cfg}")
    fi
  done

  # kiro-cli keeps its login in ~/.local/share/kiro-cli/data.sqlite3, and opencode its
  # in ~/.local/share/opencode (auth.json beside its session database) and its config
  # in ~/.config/opencode. A bind mount that deep would have the engine create
  # ~/.local, ~/.local/share and ~/.config owned by root, and every other tool
  # writing there (claude among them) would fail, so each parent that is needed gets
  # a user-owned tmpfs of its own first. ~/.cache is given one above, for the same
  # reason: opencode keeps its caches there and cannot create them in a root-owned dir.
  local -a deep=() parents=()
  local d
  for d in .local/share/kiro-cli .local/share/opencode .config/opencode; do
    if [[ -d "${HOME}/${d}" ]]; then
      deep+=("${d}")
      case "${d}" in
        .local/*) parents+=(.local .local/share) ;;
        .config/*) parents+=(.config) ;;
      esac
    fi
  done
  if [[ "${CONTAINER_HOME_PERSIST}" != "1" ]]; then
    for d in $(printf '%s\n' ${parents[@]+"${parents[@]}"} | awk '!seen[$0]++'); do
      docker_args+=(--tmpfs "${CONTAINER_HOME}/${d}:${home_tmpfs[0]}")
    done
  fi
  for d in ${deep[@]+"${deep[@]}"}; do
    docker_args+=(-v "${HOME}/${d}:${CONTAINER_HOME}/${d}")
  done

  # The terminal's own settings, by name. `docker run -t` sets TERM=xterm whatever the
  # host has, which is eight colours and no selection band: the same screen drawn from
  # a plainer palette than outside the container. COLORTERM and COLORFGBG are how a
  # program learns the colours and the light or dark background, and NO_COLOR and
  # DFS_THEME are the author's own say about both. (A TERM the container has no
  # terminfo entry for, e.g. a newer terminal's own, makes curses fall back or fail:
  # set TERM=xterm-256color for the run then.)
  for name in TERM COLORTERM COLORFGBG NO_COLOR DFS_THEME; do
    if [[ -n "${!name:-}" ]]; then
      docker_args+=(-e "${name}")
    fi
  done
  # By name only, so the key's value never lands on a command line.
  if [[ -n "${KIRO_API_KEY:-}" ]]; then
    docker_args+=(-e KIRO_API_KEY)
  fi
  # An ollama on the host, reached by socket rather than by the network: one file is
  # all of the host the container can talk to. The bootstrap listens for it.
  if [[ -n "${OLLAMA_SOCKET:-}" ]]; then
    [[ -S "${OLLAMA_SOCKET}" ]] || { echo "OLLAMA_SOCKET ${OLLAMA_SOCKET} is not a unix socket (is its socat running?)" >&2; exit 1; }
    docker_args+=(-v "${OLLAMA_SOCKET}:/run/ollama.sock" -e "CONTAINER_OLLAMA_PORT=${CONTAINER_OLLAMA_PORT:-11434}")
  fi
  local name
  for name in OPENCODE_CONFIG OPENCODE_CONFIG_CONTENT; do
    if [[ -n "${!name:-}" ]]; then
      docker_args+=(-e "${name}")
    fi
  done

  if [[ "${CONTAINER_APPARMOR_MODE}" == "unconfined" ]]; then
    docker_args+=(--security-opt apparmor=unconfined)
  fi

  docker_args+=(
    "${CONTAINER_IMAGE}"
    bash -lc "${CONTAINER_BOOTSTRAP}" --
    "$@"
  )

  if [[ "${CONTAINER_DAEMON}" == "1" ]]; then
    "${CONTAINER_ENGINE}" "${docker_args[@]}" >/dev/null
    trap - EXIT
    echo "[container] ${CONTAINER_NAME} is running detached and restarts on boot; logs: ${CONTAINER_ENGINE} logs ${CONTAINER_NAME}; remove: sandbox stop" >&2
    return
  fi
  # Not exec'd: the EXIT trap has to outlive the container to stop the sidecar.
  "${CONTAINER_ENGINE}" "${docker_args[@]}"
}

# Runs inside the container. When a mode asked for the app (CONTAINER_START_APP=1)
# and there is a command to run it, start it in the background, optionally wait
# for its port, then hand over to the agent/shell. Single-quoted so nothing is
# expanded on the host; it reads the CONTAINER_* env vars passed with -e.
read -r -d '' CONTAINER_BOOTSTRAP <<'BOOTSTRAP' || true
set -euo pipefail
mkdir -p "$HOME" "$XDG_CACHE_HOME" "$XDG_CONFIG_HOME"

app_log="$HOME/${CONTAINER_APP_LOG_NAME:-app.log}"

if [[ "${CONTAINER_START_APP:-0}" == "1" && -n "${CONTAINER_APP_CMD:-}" ]]; then
  echo "[container] starting app: ${CONTAINER_APP_CMD}" >&2
  # ⚠️ NOT ON THE TERMINAL. The agent or shell that follows owns it, and an app that
  # also reads keys from it (process-compose's TUI, anything curses) fought it for
  # the foreground, with about one key in five reaching either. So: no stdin, a
  # session of its own (`setsid`: no controlling terminal to open), and
  # process-compose told to run headless, its output going to app.log with the rest.
  # `dfs-sandbox app` still gives an app the terminal, in the foreground.
  export PC_DISABLE_TUI="${PC_DISABLE_TUI:-1}"
  setsid bash -lc "${CONTAINER_APP_CMD}" </dev/null >"$app_log" 2>&1 &
  app_pid=$!

  if [[ -n "${CONTAINER_APP_READY_PORT:-}" ]]; then
    echo "[container] waiting up to ${CONTAINER_APP_READY_TIMEOUT:-300}s for port ${CONTAINER_APP_READY_PORT}..." >&2
    ready=0
    for _ in $(seq 1 "${CONTAINER_APP_READY_TIMEOUT:-300}"); do
      if ! kill -0 "$app_pid" 2>/dev/null; then
        echo "[container] app exited before opening the port; last output:" >&2
        tail -n 40 "$app_log" >&2 || true
        break
      fi
      if (exec 3<>"/dev/tcp/127.0.0.1/${CONTAINER_APP_READY_PORT}") 2>/dev/null; then
        exec 3>&- 3<&- || true
        echo "[container] port ${CONTAINER_APP_READY_PORT} is up (app log at ${app_log})" >&2
        ready=1
        break
      fi
      sleep 1
    done
    [[ "$ready" == "1" ]] || echo "[container] carrying on without a confirmed port; check ${app_log}" >&2
  fi
fi

# The container's side of OLLAMA_SOCKET: loopback TCP to the mounted socket, so that a
# provider's baseURL can stay http://127.0.0.1:<port>/... as it is on the host.
if [[ -S /run/ollama.sock ]]; then
  port="${CONTAINER_OLLAMA_PORT:-11434}"
  nix shell github:NixOS/nixpkgs#socat -c socat "TCP-LISTEN:${port},bind=127.0.0.1,fork,reuseaddr" UNIX-CONNECT:/run/ollama.sock >"$HOME/ollama-forward.log" 2>&1 &
  fwd_pid=$!
  for _ in $(seq 1 120); do
    kill -0 "$fwd_pid" 2>/dev/null || { echo "[container] ollama forwarder exited; see \$HOME/ollama-forward.log" >&2; break; }
    (exec 3<>"/dev/tcp/127.0.0.1/${port}") 2>/dev/null && { exec 3>&- 3<&- || true; break; }
    sleep 0.5
  done
fi

exec "$@"
BOOTSTRAP

usage() {
  # Print the header comment block (everything after the shebang up to the
  # first non-comment line), stripping the leading "# ".
  awk 'NR>2 && /^#/ { sub(/^# ?/, ""); print; next } NR>2 { exit }' "${BASH_SOURCE[0]}"
}

main() {
  local mode="${1:-shell}"
  if [[ $# -gt 0 ]]; then
    shift
  fi

  case "${mode}" in
    -h|--help|help)
      usage
      exit 0
      ;;
  esac

  if [[ "${mode}" == "stop" ]]; then
    command -v "${CONTAINER_ENGINE}" >/dev/null 2>&1 || { echo "${CONTAINER_ENGINE} not found" >&2; exit 1; }
    [[ "${CONTAINER_NAME_SET}" == "0" ]] && check_daemon_slot stop
    stop_daemon
    exit 0
  fi

  resolve_nix_mode
  require_prereqs
  # A daemon keeps the repo's own name, so that `stop` and a replacing `daemon` find it.
  if [[ "${CONTAINER_NAME_SET}" == "0" ]]; then
    if [[ "${mode}" == "daemon" ]]; then
      check_daemon_slot
    else
      claim_slot
    fi
  fi

  # Modes that want the app running alongside them opt in here.
  case "${mode}" in
    shell|app|exec|codex|claude|gemini|kiro|opencode)
      CONTAINER_START_APP=1
      ;;
  esac

  if [[ "${CONTAINER_START_APP}" == "1" && -z "${CONTAINER_APP_CMD}" && "${mode}" != "app" ]]; then
    echo "[container] no app to start (no CONTAINER_APP_CMD and no scripts/start-dev.sh)" >&2
  fi

  case "${mode}" in
    shell)
      run_in_container bash
      ;;
    app)
      [[ -n "${CONTAINER_APP_CMD}" ]] || { echo "sandbox app needs CONTAINER_APP_CMD or scripts/start-dev.sh" >&2; exit 1; }
      # Run the app in the foreground instead of backgrounding it.
      CONTAINER_START_APP=0
      run_in_container bash -lc "exec ${CONTAINER_APP_CMD}"
      ;;
    daemon)
      CONTAINER_DAEMON=1
      if [[ $# -gt 0 ]]; then
        run_in_container "$@"
      else
        [[ -n "${CONTAINER_APP_CMD}" ]] || { echo "sandbox daemon needs a command, CONTAINER_APP_CMD or scripts/start-dev.sh" >&2; exit 1; }
        run_in_container bash -lc "exec ${CONTAINER_APP_CMD}"
      fi
      ;;
    run|exec)
      [[ $# -gt 0 ]] || { echo "sandbox ${mode} requires a command" >&2; exit 1; }
      run_in_container "$@"
      ;;
    codex)
      run_in_container bash -lc 'exec nix shell github:NixOS/nixpkgs/nixos-unstable#codex -c codex --sandbox danger-full-access "$@"' -- "$@"
      ;;
    claude)
      run_in_container bash -lc 'NIXPKGS_ALLOW_UNFREE=1 exec nix shell --impure github:NixOS/nixpkgs#claude-code -c claude --dangerously-skip-permissions "$@"' -- "$@"
      ;;
    gemini)
      run_in_container bash -lc 'NIXPKGS_ALLOW_UNFREE=1 exec nix shell --impure github:numtide/llm-agents.nix#gemini-cli -c gemini "$@"' -- "$@"
      ;;
    kiro)
      # kiro-cli-unwrapped, not kiro-cli: nixpkgs' kiro-cli is a bwrap FHS env, and
      # bwrap cannot make its namespaces in a container with every capability
      # dropped. The unwrapped binaries are already patched to run from the store.
      run_in_container bash -lc 'NIXPKGS_ALLOW_UNFREE=1 KIRO_NO_AUTO_UPDATE=1 exec nix shell --impure github:NixOS/nixpkgs#kiro-cli-unwrapped -c kiro-cli chat --v3 --trust-all-tools "$@"' -- "$@"
      ;;
    opencode)
      # --auto is its trust-everything flag, as --trust-all-tools is kiro's: the
      # container is the boundary.
      run_in_container bash -lc 'NIXPKGS_ALLOW_UNFREE=1 OPENCODE_DISABLE_AUTOUPDATE=true exec nix shell --impure github:NixOS/nixpkgs#opencode -c opencode --auto "$@"' -- "$@"
      ;;
    *)
      usage
      exit 1
      ;;
  esac
}

# Sourced by test_sandbox.py, which stubs the host lookups; run, it starts main.
if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
  main "$@"
fi
