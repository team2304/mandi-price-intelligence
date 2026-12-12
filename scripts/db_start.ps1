# Start the portable PostgreSQL 17 server (no admin needed). Run after every reboot.
& "C:\Users\you\tools\pgsql\bin\pg_ctl.exe" -D "C:\Users\you\tools\pgdata" -l "C:\Users\you\tools\pgdata\server.log" -o "-p 5432" start
