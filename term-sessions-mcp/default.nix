{ bashInteractive, buildNpmPackage, importNpmLock, lib, makeWrapper, nodejs_22, python3 }:

buildNpmPackage {
  pname = "term-sessions-mcp";
  version = (lib.importJSON ./package.json).dependencies.term-sessions-mcp;
  src = ./.;
  nodejs = nodejs_22;
  npmDeps = importNpmLock { npmRoot = ./.; };
  npmConfigHook = importNpmLock.npmConfigHook;
  # Build the PTY binding locally. Headless terminals need no Chromium download.
  npmRebuildFlags = [ "node-pty" ];
  npm_config_build_from_source = "true";
  nativeBuildInputs = [ makeWrapper python3 ];
  dontNpmBuild = true;

  installPhase = ''
    runHook preInstall
    mkdir -p "$out/lib" "$out/bin"
    cp -R node_modules "$out/lib/"
    src="$out/lib/node_modules/term-sessions-mcp/dist/src"
    substituteInPlace "$src/server/session-server-v3.js" \
      --replace-fail /bin/bash ${bashInteractive}/bin/bash \
      --replace-fail 'const env = { ...process.env, ...options.env };' \
        'const env = { ...process.env, ...options.env }; delete env.SESSION_SERVER_TOKEN;'
    # The WebSocket client authenticates in the query string.
    substituteInPlace "$src/server/request-guard.js" \
      --replace-fail 'clip(req.url ?? ' 'clip(req.url?.split("?")[0] ?? '
    makeWrapper ${nodejs_22}/bin/node "$out/bin/session-server" \
      --add-flags "$src/server/start-session-server.js"
    makeWrapper ${nodejs_22}/bin/node "$out/bin/terminal-sessions-mcp" \
      --add-flags "$src/mcp/mcp-stdio-server.js"
    runHook postInstall
  '';

  doInstallCheck = true;
  installCheckPhase = ''
    runHook preInstallCheck
    timeout 60 python3 ${../tests/terminal-sessions.py} "$out/bin" ${bashInteractive}/bin/bash
    runHook postInstallCheck
  '';

  meta = {
    description = "Persistent terminal sessions with a headless server and stdio MCP client";
    homepage = "https://github.com/antra-tess/terminal-sessions-mcp";
    platforms = [ "x86_64-linux" ];
  };
}
