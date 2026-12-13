# Stop the portable PostgreSQL 17 server. Uses MANDI_PG_HOME / MANDI_PG_DATA as in db_start.ps1.
$pgHome = $env:MANDI_PG_HOME
if (-not $pgHome) { throw "Set MANDI_PG_HOME to your PostgreSQL folder (the one containing bin\)." }
$pgData = if ($env:MANDI_PG_DATA) { $env:MANDI_PG_DATA } else { Join-Path (Split-Path $pgHome) "pgdata" }
& (Join-Path $pgHome "bin\pg_ctl.exe") -D $pgData stop
