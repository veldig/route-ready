"""Synthetic roster lookup and transactional assignment storage."""

import json
import sqlite3
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4


def overlaps(start, end, intervals):
    return any(start < stop and begin < end for begin, stop in intervals)


def spoken_time(minutes):
    hour, minute = divmod(minutes, 60)
    clock = str(hour % 12 or 12)
    if minute:
        clock += f":{minute:02d}"
    return f"{clock} {'A.M.' if hour < 12 else 'P.M.'}"


@dataclass(frozen=True)
class Proposal:
    id: str
    route_id: str
    driver_id: str


class Roster:
    def __init__(self):
        data = json.loads(Path(__file__).with_name("roster.json").read_text())
        self.routes = {route["id"]: route for route in data["routes"]}
        self.drivers = {driver["id"]: driver for driver in data["drivers"]}

    def eligible(self, driver_id, route_id, assignments):
        driver = self.drivers[driver_id]
        route = self.routes[route_id]
        start, end = route["start"], route["end"]
        shift_start, shift_end = driver["shift"]
        committed = [
            (row["start_minute"], row["end_minute"])
            for row in assignments if row["driver_id"] == driver_id
        ]
        return (
            route["qualification"] in driver["qualifications"]
            and shift_start <= start < end <= shift_end
            and not overlaps(start, end, driver["busy"])
            and not overlaps(start, end, committed)
        )

    def readback(self, route_id, driver_id):
        route = self.routes[route_id]
        return (
            f'{self.drivers[driver_id]["name"]} for {route["name"]}, '
            f'tomorrow at {spoken_time(route["start"])} Eastern'
        )


class DispatchStore:
    def __init__(self, path, roster):
        self.path = Path(path)
        self.roster = roster
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self.connect()) as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("""
                CREATE TABLE IF NOT EXISTS assignments (
                    proposal_id TEXT PRIMARY KEY,
                    scope TEXT NOT NULL,
                    service_date TEXT NOT NULL,
                    route_id TEXT NOT NULL,
                    driver_id TEXT NOT NULL,
                    start_minute INTEGER NOT NULL,
                    end_minute INTEGER NOT NULL,
                    assigned_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE (scope, service_date, route_id)
                )
            """)

    def connect(self):
        db = sqlite3.connect(self.path, timeout=2, isolation_level=None)
        db.row_factory = sqlite3.Row
        return db

    @contextmanager
    def write_transaction(self):
        with closing(self.connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            with db:
                yield db

    @staticmethod
    def day_assignments(db, scope, service_date):
        return db.execute(
            "SELECT * FROM assignments WHERE scope = ? AND service_date = ?",
            (scope, service_date),
        ).fetchall()

    def lookup_roster(self, scope, service_date, route_id):
        with closing(self.connect()) as db:
            assignments = self.day_assignments(db, scope, service_date)
        for row in assignments:
            if row["route_id"] == route_id:
                return "covered", row["driver_id"]
        for driver_id in self.roster.drivers:
            if self.roster.eligible(driver_id, route_id, assignments):
                return "available", Proposal(uuid4().hex, route_id, driver_id)
        return "unavailable", None

    def confirm(self, scope, service_date, proposal):
        with self.write_transaction() as db:
            assignments = self.day_assignments(db, scope, service_date)
            for row in assignments:
                if row["proposal_id"] == proposal.id:
                    return "duplicate"
                if row["route_id"] == proposal.route_id:
                    return "changed"
            if not self.roster.eligible(proposal.driver_id, proposal.route_id, assignments):
                return "changed"
            route = self.roster.routes[proposal.route_id]
            db.execute(
                """INSERT INTO assignments (
                    proposal_id, scope, service_date, route_id, driver_id, start_minute, end_minute
                ) VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (proposal.id, scope, service_date, proposal.route_id, proposal.driver_id,
                 route["start"], route["end"]),
            )
            return "assigned"
