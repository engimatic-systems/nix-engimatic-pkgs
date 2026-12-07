{ bun, fetchurl }:

bun.overrideAttrs (final: _: {
  version = "1.4.4";
  src = fetchurl {
    url = "https://github.com/oven-sh/bun/releases/download/bun-v${final.version}/bun-linux-x64.zip";
    hash = "sha256-v4zL+ysLgBWeD5ptFcVTF63YB3U028YTCj7bUvzLOVw=";
  };
})
