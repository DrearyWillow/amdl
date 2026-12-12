# amdl

download apple music tracks, albums, playlists, and artists.

```bash
amdl [-d DIRECTORY] [--save-dir] [url]
amdl --logout
```

installation:

```bash
uv tool install git+https://github.com/DrearyWillow/amdl.git
```

on the first run, amdl opens a browser for you to log in to your apple music account. auth tokens are stored in your system keyring (or a private local config file if no system keyring is available) for subsequent runs.
