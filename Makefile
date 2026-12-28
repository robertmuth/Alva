tests:
	python3 query_engine_test.py
	python3 query_parse.py < TestData/query_parse_tests.txt  > query_parse_tests.actual
	diff query_parse_tests.actual TestData/query_parse_tests.golden
	$(MAKE) server_test
	@echo "TESTS PASSED"

query_tests:
	python3 query_engine_test.py
	python3 query_parse.py < TestData/query_parse_tests.txt  > query_parse_tests.actual
	diff query_parse_tests.actual TestData/query_parse_tests.golden
	python3 query_metainfo.py TestData/track_cache_test.json < TestData/concrete_queries.txt  > query_metainfo_tests.actual
	diff query_metainfo_tests.actual TestData/concrete_queries.golden

	@echo "TESTS PASSED"



TMP_DIR_PLAYLIST=/tmp/ap_server_test/playlists
TMP_DIR_SONG=/tmp/ap_server_test/song
TEST_SONG_CACHE=TestData/track_cache_test.json



server_test:
	rm -rf $(TMP_DIR_PLAYLIST) $(TMP_DIR_SONG)
	mkdir -p $(TMP_DIR_PLAYLIST) $(TMP_DIR_SONG)
	uv run --with  glib,PyGObject,flask,mutagen server.py $(TMP_DIR_PLAYLIST) $(TMP_DIR_SONG) $(TEST_SONG_CACHE) --port 5155 --skip_cache_update & \
	spid=$$!; \
	trap "kill $$spid 2>/dev/null" EXIT; \
	for i in $$(seq 1 50); do \
		python3 -c "import socket; socket.create_connection(('127.0.0.1', 5155), 0.2).close()" 2>/dev/null && break; \
		sleep 0.1; \
	done; \
	python3 client_playlist_test.py 127.0.0.1:5155 &&\
	python3 client_track_test.py 127.0.0.1:5155



dep-tree:
	uv tree

dep-sync:
	uv sync --upgrade

dep-list-versions:
	uv tree --outdated --depth=1


cloc:
	cloc quiet  --by-file --hide-rate --docstring-as-code *.py

# uv run --with glib,textual,gst,PyGObject textual run --dev ./app.py  localhost:5000
debug_monitor:
	uv run textual console

launch_player:
	uv run ./audio_player.py  song files


launch_server:
	uv run --offline --with glib,flask,mutagen server.py /music/0_Playlist /music TestData/song_cache.json.gz --port 5000



launch_track_browser:
	uv run --offline --with glib,PyGObject,textual,textual_image,gst,PyGObject ./track_browser.py

launch_track_browser_with_player:
	uv run --offline --with glib,textual,textual_image,gst,PyGObject ./track_browser_with_player.py

launch_alva:
	uv run --offline --with glib,textual,textual_image,gst,PyGObject ./alva.py

playlist_browser:
	uv run --offline --with glib,textual,gst,PyGObject  ./playlist_browser.py
