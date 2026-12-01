{
  lib,
  stdenvNoCC,
  stdenv,
  fetchurl,
  autoPatchelfHook,
  makeWrapper,
  desktop-file-utils,
  herdr-core,
  libxcb,
  libxkbcommon,
  libglvnd,
  vulkan-loader,
  wayland,
}:

let
  release = builtins.fromJSON (builtins.readFile ./releases/herdr-app.json);
in
assert lib.assertMsg (lib.versionAtLeast herdr-core.version release.core_min)
  "Herdr Desktop ${release.version} requires Herdr Core ${release.core_min} or newer, but the flake pins ${herdr-core.version}";
stdenvNoCC.mkDerivation (finalAttrs: {
  pname = "herdr-app";
  inherit (release) version;

  src = fetchurl {
    url = "https://releases.herdr.dev/app/${finalAttrs.version}/herdr-app-linux-x86_64.tar.gz";
    inherit (release) hash;
  };

  sourceRoot = "herdr-app";
  dontBuild = true;
  dontStrip = true;
  strictDeps = true;

  nativeBuildInputs = [ autoPatchelfHook makeWrapper ];
  nativeInstallCheckInputs = [ desktop-file-utils ];
  buildInputs = [ libxcb libxkbcommon stdenv.cc.cc.lib ];
  runtimeDependencies = [ libglvnd vulkan-loader wayland libxkbcommon ];

  installPhase = ''
    runHook preInstall
    install -Dm755 herdr-app "$out/libexec/herdr-app"
    # The upstream updater looks for this SVG alongside the executable.
    install -Dm644 herdr-app.svg "$out/share/icons/hicolor/scalable/apps/herdr-app.svg"
    install -Dm644 -t "$out/share/licenses/herdr-app" LICENSE THIRD-PARTY-NOTICES
    makeWrapper "$out/libexec/herdr-app" "$out/bin/herdr-app" \
      --prefix PATH : "${lib.makeBinPath [ herdr-core ]}"

    mkdir -p "$out/share/applications"
    cat > "$out/share/applications/herdr-app.desktop" <<DESKTOP
    [Desktop Entry]
    Type=Application
    Name=Herdr
    Exec=$out/bin/herdr-app
    Icon=herdr-app
    Terminal=false
    Categories=Development;
    DESKTOP
    runHook postInstall
  '';

  doInstallCheck = true;
  installCheckPhase = ''
    runHook preInstallCheck
    export HOME="$TMPDIR/app-home" HERDR_TELEMETRY=0
    mkdir -p "$HOME"
    test "$("$out/bin/herdr-app" --version)" = "herdr-app ${finalAttrs.version}"
    "$out/bin/herdr-app" --help > /dev/null
    desktop="$out/share/applications/herdr-app.desktop"
    desktop-file-validate "$desktop"
    grep -Fx "Exec=$out/bin/herdr-app" "$desktop"
    grep -Fx 'Icon=herdr-app' "$desktop"
    test -s "$out/share/icons/hicolor/scalable/apps/herdr-app.svg"
    test "$("${herdr-core}/bin/hc" --version)" = "hc ${herdr-core.version}"
    runHook postInstallCheck
  '';

  meta = {
    description = "Herdr desktop app for managing terminal and agent sessions";
    homepage = "https://herdr.dev/";
    license = lib.licenses.asl20;
    platforms = [ "x86_64-linux" ];
    mainProgram = "herdr-app";
    sourceProvenance = [ lib.sourceTypes.binaryNativeCode ];
  };
})
