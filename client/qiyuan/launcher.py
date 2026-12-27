import json


def launcher(root, base, local):
    # The distribution contains only the public launch modules, no SDK keys.
    from .sdk import launcher, qiyuan_config

    cfg = root / "config" / "config.json"
    cfg.parent.mkdir(parents=True, exist_ok=True)
    cfg.write_text(
        json.dumps(
            dict(
                base_api_path=base,
                base_local_api_path=local,
                browser_base_path=base,
                fingerprint=qiyuan_config.DEFAULT_FINGERPRINT_CONFIG,
            )
        ),
        encoding="utf8",
    )
    return launcher.BrowserLauncher(str(root))
