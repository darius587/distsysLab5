# Laboratory Work 5 — Failure Detection and Fallback Reads

Three Flask services: Primary (5001), Replica (5002), Orders (5003). Both catalogs expose GET /health. Order always tries Primary first with a 1-second Requests timeout, then Replica on request failure. Replica accepts internal replication but has no client product-write endpoint. Primary saves its product in primary_state.json to preserve the version across restarts. Replica and orders remain in memory. Async replication uses a 5-second daemon thread; stopping Primary cancels pending replication. This is a local teaching system, not production-grade durable replication.

## Windows PowerShell setup

```powershell
cd "C:\Распр системы\Lab 5"
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe run_experiments.py
```

Extract the ZIP contents directly into the folder. Stop existing services before running the script. It starts and stops all three services, resets the initial product for the experiment, restores any prior primary state afterward, checks actual results and writes `logs/combined.log` and `RESULTS.md`. No fabricated logs are supplied. The script must be run locally to produce submission evidence.

## Manual live demonstration

Use three PowerShell windows in the project folder. Before starting, remove `primary_state.json` if present (only to reset this lab's test data). Start one service per window:

```powershell
.\.venv\Scripts\python.exe catalog_replica.py
.\.venv\Scripts\python.exe catalog_primary.py
.\.venv\Scripts\python.exe orders.py
```

In a fourth window define these commands:

```powershell
function New-Order { Invoke-RestMethod -Method Post -Uri http://127.0.0.1:5003/orders -ContentType 'application/json' -Body '{"product_id":1,"quantity":1}' | ConvertTo-Json }
Invoke-RestMethod -Method Put -Uri http://127.0.0.1:5001/products/1 -ContentType 'application/json' -Body '{"price":450000,"mode":"sync"}'
New-Order
```

1. Normal: source primary, version 2, price 450000.
2. Stop only Primary with Ctrl+C. Run `New-Order`: replica, version 2. Inspect Orders terminal for connection error.
3. Restart Primary using its original command. Run `New-Order`: primary, version 2.
4. Configure slow primary using the command below, then `New-Order`: replica after about one second. GET /health still succeeds.

```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:5001/admin/delay -ContentType 'application/json' -Body '{"seconds":3}'
New-Order
Invoke-RestMethod http://127.0.0.1:5001/health
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:5001/admin/delay -ContentType 'application/json' -Body '{"seconds":0}'
```

5. Stale replica: update price asynchronously and immediately stop Primary with Ctrl+C (within five seconds). Then run `New-Order`. The replica should return version 2 and price 450000 while the primary had version 3 and price 400000. The automated script makes this timing easier.

```powershell
Invoke-RestMethod -Method Put -Uri http://127.0.0.1:5001/products/1 -ContentType 'application/json' -Body '{"price":400000,"mode":"async"}'
```

## Defence questions (A2 English)

1. Why did Order switch to the replica? — The primary did not answer in time or the request failed. Order reads from the replica instead.
2. Does a timeout prove that the primary stopped? — No. The primary can be running but slow or overloaded.
3. Why can a replica return an old price? — Replication takes time. The replica may not have the latest update.
4. What does failover provide, and what is its limitation? — It helps the service continue reading. But the data may be old, and both services can fail.
