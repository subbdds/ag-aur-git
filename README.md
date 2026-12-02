# aurg

`aurg` wraps `yay` or `paru` and scans AUR build files before installation. It uses local rules and supports Google Gemini and DeepSeek Flash. Packages classified as dangerous are blocked unless explicitly allowed.

It is an advisory tool, not a security boundary. Review AUR build files before installing them.

## Install

Requires Python 3.11 or later and either `yay` or `paru`.

```sh
makepkg -si
aurg setup
```

Setup writes configuration to `~/.config/aurg/`. Choose **DeepSeek Flash** and enter your DeepSeek API key. The default model for this provider is `deepseek-flash`. Google Gemini is the default provider.

You can also select DeepSeek using `AURG_PROVIDER=deepseek` and supply the key through the `DEEPSEEK_API_KEY` environment variable or `~/.config/aurg/secrets.env`.

## Usage

Pass AUR-helper arguments directly:

```sh
aurg -S package-name
aurg -Syu
```

Other commands:

```sh
aurg scan ./PKGBUILD
aurg rescan
aurg --help
```

Use `--no-ai` to scan with local rules only.
