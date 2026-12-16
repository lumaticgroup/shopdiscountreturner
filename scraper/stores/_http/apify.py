"""Reserve each external collection once per UTC day, including across restarts."""

import db


async def daily_rows(client, day, dry_run, key, actor, cap, payload, limit):
    run_id = db.get_setting(key + ":run:" + day)
    if not run_id:
        # Reserve before POST. A network timeout may still have started a billed run.
        if dry_run or not db.reserve_once(key + ":reserved:" + day):
            raise RuntimeError("Daily run unavailable")
        response = await client.post(actor + "/runs", params={"maxTotalChargeUsd": cap, "timeout": 150},
                                     json=payload)
        response.raise_for_status()
        run_id = response.json()["data"]["id"]
        db.set_setting(key + ":run:" + day, run_id)
    for _ in range(3):
        response = await client.get(f"actor-runs/{run_id}", params={"waitForFinish": 55})
        response.raise_for_status()
        run = response.json()["data"]
        if run["status"] not in ("READY", "RUNNING"):
            break
    if run["status"] != "SUCCEEDED":
        raise RuntimeError("Apify collection did not succeed")
    response = await client.get(f"datasets/{run['defaultDatasetId']}/items", params={"limit": limit})
    response.raise_for_status()
    return response.json()
