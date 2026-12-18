# GTA VI Xbox Save Importer

Import GTA VI saves downloaded from Xbox Cloud Saves into Mystical Console's local save storage.

## Requirements

- Windows and Python 3.12 or newer.
- Your own saves downloaded using [xbox-cloud-save-downloader](https://github.com/ardax12/xbox-cloud-save-downloader).
- The game's local save folder. Launch the game at least once to create it.

No third-party packages or `pip` installation required.

## How to import a save

1. Download your saves using [xbox-cloud-save-downloader](https://github.com/ardax12/xbox-cloud-save-downloader). Keep the entire game export folder, including `export_manifest.json` and `raw_atoms`.
2. Close the game and its launcher.
3. Find the destination folder: it is named `00000000-0000-0000-0000-00007952987a` and contains save containers such as `Player~…`.
4. Open PowerShell in the importer's folder and run the following command, replacing the example paths with your own:

```powershell
py .\import_saves.py "D:\game export folder" "D:\destination folder"
```

This is a **dry run: nothing is written**. `ADD` means a save will be added; `SKIP existing` means it already exists and will be left unchanged.

If the plan looks correct, run the same command with `--apply`:

```powershell
py .\import_saves.py "D:\game export folder" "D:\destination folder" --apply
```

If you see an XUID mismatch warning, the local profile and Xbox account have different identifiers. If you intentionally want to import your saves into this local profile, add `--allow-cross-profile`:

```powershell
py .\import_saves.py "D:\game export folder" "D:\destination folder" --apply --allow-cross-profile
```

Once the import finishes, launch the game and load your save.

## What the importer does

It copies data from `raw_atoms` into a local save container and creates the required `manifest` and `blobs` files. This transfer method has been verified by successfully loading an imported save in the game.

- Creates a backup of `saves` next to the original folder before writing.
- Checks the size and SHA-256 hash of the data being copied.
- Never replaces existing containers or modifies the downloaded export.
- Supports GTA VI only; does not upload saves back to Xbox.

This is a standalone local tool, not part of xbox-cloud-save-downloader.

## License

Licensed under the [Zero-Clause BSD (0BSD) license](LICENSE).
