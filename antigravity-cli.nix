{
  lib,
  stdenvNoCC,
  fetchurl,
  autoPatchelfHook,
  makeWrapper,
  jq,
}:

let
  release = lib.importJSON ./releases/antigravity-cli.json;
in
stdenvNoCC.mkDerivation {
  pname = "antigravity-cli";
  inherit (release) version;

  src = fetchurl { inherit (release) url hash; };
  sourceRoot = ".";
  strictDeps = true;
  dontBuild = true;
  nativeBuildInputs = [ autoPatchelfHook makeWrapper ];
  nativeInstallCheckInputs = [ jq ];

  installPhase = ''
    runHook preInstall
    install -Dm755 antigravity "$out/libexec/antigravity"
    makeWrapper "$out/libexec/antigravity" "$out/bin/agy" \
      --set AGY_CLI_DISABLE_AUTO_UPDATE true
    runHook postInstall
  '';

  doInstallCheck = true;
  installCheckPhase = ''
    runHook preInstallCheck
    export HOME="$TMPDIR/agy-check-home"
    mkdir -p "$HOME"
    test "$("$out/bin/agy" --version)" = "${release.version}"
    "$out/bin/agy" --help > "$TMPDIR/agy-help" 2>&1
    grep -q 'acp' "$TMPDIR/agy-help"
    echo '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":1,"clientCapabilities":{}}}' \
      | timeout 15 "$out/bin/agy" acp --stdio --disable-telemetry \
      | jq -e --arg version "${release.version}" '
          .id == 1 and .result.protocolVersion == 1 and .result.agentInfo.version == $version
        ' > /dev/null
    runHook postInstallCheck
  '';

  meta = {
    description = "Google Antigravity CLI and Agent Client Protocol server";
    homepage = "https://antigravity.google/docs/cli/";
    license = lib.licenses.unfree;
    platforms = [ "x86_64-linux" ];
    mainProgram = "agy";
    sourceProvenance = [ lib.sourceTypes.binaryNativeCode ];
  };
}
