# Alva - A TUI Music Player



## Goals

* Focus on locally stored music track
* Small code base (<< 10kLOC)
* Few dependencies
* TUI (not GUI)
* Easy managing of many Playlist in .m3u format
* Works nicely with at least 100,000 (local) songs
* Fast even when doing a cold start and all metadata has to be re-read
* Strong protection of high value artifacts like playlists
* Multiple views/windows into the same data without corruption due to race conditions
* Playlists are readonly until explicitly unlocked
* Mostly self explanatory through intuitive design and built-in help texts.
* Basic metadata editing

## Non-Goals

* Internationalization of UI
* Deep integration with online services (musicbrains, spotify, etc.
  (scrobble being a possible exception)
* Support of non-local music files (streaming services, radio stations)
* Platforms other than Linux
* Unnecessary sound/audio control (except track-replain gain). Volume control
  equalization, etc. must be controlled via pipewire/pulse/audio


## Design

* Python implementation
* Client - server architecture so that multiple windows can be opened
* Server has the meta information and does the locking of playlist
* Audio play via Gst (Gstreamer)
* TUI rendering via textual
* Dependency handling via `uv`


## Useful Commands

* start server under localhost:5000.
  Playlists are assumed to be m3u files in PLAYLIST_DIR.
  Tracks are potentially all files in the MUSIC_DIR subtree.
  METADATA_CACHE.gz caches the metadata for all mucic tracks and will
  created/updated when necessary.

  `uv run --with flask,mutagen server.py PLAYLIST_DIR  MUSIC_DIR METADATA_CACHE.gz`

* start a client (assumes localhost:5000):

  `uv run --with glib,textual,gst,PyGObject,mutagen,textual,textual_image ./alva.py`
  or
  `uv run --with glib,textual,gst,PyGObject,mutagen,textual,textual_image textual run --dev ./alva.py`


* launch textual console:

  `uv run textual console -x EVENT`

* show dependencies:

  `uv tree`

* Diagnose problems with specific files:

  `gst-play-1.0 --gst-debug=*:3 "/path/to/your/file.flac"`