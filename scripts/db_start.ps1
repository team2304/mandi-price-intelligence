# Start a portable PostgreSQL 17 server (no admin needed). Run after every reboot.
# Set MANDI_PG_HOME to the folder holding bin\ (and, optionally, MANDI_PG_DATA to the data directory).
#   $env:MANDI_PG_HOME = "C:\path\to\pgsql"
$pgHome = $env:MANDI_PG_HOME
if (-not $pgHome) { throw "Set MANDI_PG_HOME to your PostgreSQL folder (the one containing bin\)." }
$pgData = if ($env:MANDI_PG_DATA) { $env:MANDI_PG_DATA } else { Join-Path (Split-Path $pgHome) "pgdata" }
& (Join-Path $pgHome "bin\pg_ctl.exe") -D $pgData -l (Join-Path $pgData "server.log") -o "-p 5432" start
