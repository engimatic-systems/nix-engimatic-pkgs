{ buildNpmPackage, callPackage, importNpmLock, lib, makeWrapper, nodejs_22, stdenv }:

let
  bun = callPackage ./bun.nix {};
in
buildNpmPackage {
  pname = "connectome-host";
  version = (lib.importJSON ./package.json).dependencies."@animalabs/connectome-host";
  src = ./.;
  nodejs = nodejs_22;
  npmDeps = importNpmLock { npmRoot = ./.; };
  npmConfigHook = importNpmLock.npmConfigHook;
  dontNpmBuild = true;
  passthru = { inherit bun; };
  nativeBuildInputs = [ makeWrapper ];

  installPhase = ''
    runHook preInstall
    mkdir -p "$out/lib/connectome" "$out/bin"
    cp -R node_modules "$out/lib/connectome/"
    host="$out/lib/connectome/node_modules/@animalabs/connectome-host"
    makeWrapper ${bun}/bin/bun "$out/bin/connectome-host" \
      --add-flags "$host/src/index.ts" \
      --prefix PATH : "${lib.makeBinPath [ bun nodejs_22 ]}" \
      --prefix LD_LIBRARY_PATH : "${lib.makeLibraryPath [ stdenv.cc.cc.lib ]}"
    makeWrapper ${bun}/bin/bun "$out/bin/connectome" \
      --add-flags "$host/src/cli/connectome.ts" \
      --prefix PATH : "${lib.makeBinPath [ bun nodejs_22 ]}" \
      --prefix LD_LIBRARY_PATH : "${lib.makeLibraryPath [ stdenv.cc.cc.lib ]}"
    runHook postInstall
  '';

  doInstallCheck = true;
  installCheckPhase = ''
    runHook preInstallCheck
    mkdir -p "$TMPDIR/audit"
    "$out/bin/connectome-host" --audit-stores "$TMPDIR/audit"
    "$out/bin/connectome" help
    runHook postInstallCheck
  '';

  meta = {
    description = "Recipe-driven agent host for the Connectome stack";
    homepage = "https://github.com/anima-research/connectome-host";
    mainProgram = "connectome-host";
    platforms = [ "x86_64-linux" ];
  };
}
