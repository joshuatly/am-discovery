# Gunicorn configuration
# Must stay at 1 worker — the polling scheduler runs as in-process background threads.
workers = 1
# Threads let the app keep answering while one request waits for Apple Music or
# MusicBrainz. With the "sync" worker every other request, the Docker health check
# included, waited too.
worker_class = "gthread"
threads = 8
timeout = 120
accesslog = "-"
errorlog = "-"
