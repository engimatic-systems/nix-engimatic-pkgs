{
  lib,
  stdenvNoCC,
  fetchurl,
  coreutils,
  jq,
}:

let
  release = builtins.fromJSON (builtins.readFile ./releases/herdr-core.json);
in
stdenvNoCC.mkDerivation (finalAttrs: {
  pname = "herdr-core";
  inherit (release) version;

  src = fetchurl {
    url = "https://releases.herdr.dev/core/${finalAttrs.version}/herdr-core-linux-x86_64.tar.gz";
    inherit (release) hash;
  };

  sourceRoot = ".";
  dontBuild = true;
  dontStrip = true;
  strictDeps = true;

  installPhase = ''
    runHook preInstall
    install -Dm755 herdr-core "$out/bin/herdr-core"
    ln -s herdr-core "$out/bin/hc"
    install -Dm644 -t "$out/share/licenses/herdr-core" LICENSE THIRD-PARTY-NOTICES
    runHook postInstall
  '';

  doInstallCheck = true;
  nativeInstallCheckInputs = [ jq ];
  installCheckPhase = ''
    runHook preInstallCheck
    export HOME="$TMPDIR/core-home"
    export XDG_CONFIG_HOME="$HOME/config" XDG_DATA_HOME="$HOME/data"
    export XDG_CACHE_HOME="$HOME/cache" XDG_STATE_HOME="$HOME/state" XDG_RUNTIME_DIR="$HOME/run"
    export HERDR_TELEMETRY=0
    mkdir -m700 -p "$XDG_RUNTIME_DIR"

    test "$("$out/bin/herdr-core" --version)" = "hc ${finalAttrs.version}"
    test "$("$out/bin/hc" --version)" = "hc ${finalAttrs.version}"
    trap 'timeout 10 "$out/bin/hc" server stop >/dev/null' EXIT
    test "$(timeout 20 "$out/bin/hc" exec ${coreutils}/bin/printf herdr-smoke)" = herdr-smoke
    timeout 10 "$out/bin/hc" server status --json \
      | jq -e --arg version "${finalAttrs.version}" '.version == $version and .installed_by == "nix"' > /dev/null
    timeout 10 "$out/bin/hc" server stop
    trap - EXIT
    runHook postInstallCheck
  '';

  meta = {
    description = "Herdr terminal and agent session server and CLI";
    homepage = "https://herdr.dev/";
    license = lib.licenses.asl20;
    platforms = [ "x86_64-linux" ];
    mainProgram = "herdr-core";
    sourceProvenance = [ lib.sourceTypes.binaryNativeCode ];
  };
})
