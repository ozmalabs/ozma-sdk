# SPDX-License-Identifier: MIT
"""Transactional capacity reservations and usage accounting."""

import json
import sqlite3
from contextlib import closing


class Accounts:
    def __init__(self, path, limits):
        if not isinstance(limits, dict) or any(
            type(k) is not str or not k.strip() or type(v) is not int or v < 0 for k, v in limits.items()
        ):
            raise ValueError('limits must map resource names to nonnegative integers')
        self.path = str(path)
        self.limits = dict(limits)
        with closing(self._connect()) as db:
            db.execute(
                'CREATE TABLE IF NOT EXISTS account_limits(resource TEXT PRIMARY KEY, capacity INTEGER NOT NULL)'
            )
            db.execute(
                'CREATE TABLE IF NOT EXISTS account_orders(order_id TEXT PRIMARY KEY, resource TEXT NOT NULL, units INTEGER NOT NULL, start INTEGER NOT NULL, end INTEGER NOT NULL, actual INTEGER, rate INTEGER)'
            )
            db.execute('BEGIN IMMEDIATE')
            existing = dict(db.execute('SELECT resource,capacity FROM account_limits'))
            if existing and existing != self.limits:
                db.rollback()
                raise ValueError('limits do not match persisted accounts')
            if not existing:
                db.executemany('INSERT INTO account_limits VALUES(?,?)', self.limits.items())
            db.commit()

    def _connect(self):
        db = sqlite3.connect(self.path, timeout=30, isolation_level=None)
        db.execute('PRAGMA busy_timeout=30000')
        return db

    @staticmethod
    def _text(value, label):
        if type(value) is not str or not value.strip():
            raise ValueError(f'{label} must be a nonempty string')

    def reserve(self, order, resource, units, start, end):
        self._text(order, 'order')
        self._text(resource, 'resource')
        if (
            type(units) is not int
            or units <= 0
            or type(start) is not int
            or type(end) is not int
            or start >= end
        ):
            raise ValueError('units must be positive and start < end must be integers')
        db = self._connect()
        try:
            db.execute('BEGIN IMMEDIATE')
            prior = db.execute(
                'SELECT resource,units,start,end FROM account_orders WHERE order_id=?', (order,)
            ).fetchone()
            request = (resource, units, start, end)
            if prior:
                if prior != request:
                    raise ValueError('order replay differs from reservation')
                db.commit()
                return
            if resource not in self.limits:
                raise ValueError('unknown resource')
            peak = db.execute(
                """SELECT COALESCE(MAX(load),0) FROM (
                SELECT SUM(units) load FROM account_orders
                WHERE resource=? AND start < ? AND end > ? GROUP BY start
            )""",
                (resource, end, start),
            ).fetchone()[0]
            # Evaluate load at every existing start and the new start, capturing all half-open intervals.
            peak = max(
                peak,
                db.execute(
                    """SELECT COALESCE(MAX((SELECT COALESCE(SUM(x.units),0) FROM account_orders x
                WHERE x.resource=? AND x.start<=t.t AND x.end>t.t)+?),0) FROM (
                SELECT ? AS t UNION SELECT start FROM account_orders WHERE resource=? AND start>=? AND start<?
            ) t""",
                    (resource, units, start, resource, start, end),
                ).fetchone()[0],
            )
            if peak > self.limits[resource]:
                raise ValueError('capacity exceeded')
            db.execute(
                'INSERT INTO account_orders(order_id,resource,units,start,end) VALUES(?,?,?,?,?)',
                (order, *request),
            )
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def settle(self, order, actual, rate):
        self._text(order, 'order')
        if type(actual) is not int or actual < 0 or type(rate) is not int or rate < 0:
            raise ValueError('actual and rate must be nonnegative integers')
        db = self._connect()
        try:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute(
                'SELECT units,actual,rate FROM account_orders WHERE order_id=?', (order,)
            ).fetchone()
            if row is None:
                raise ValueError('unknown order')
            if actual > row[0]:
                raise ValueError('actual usage exceeds reservation')
            if row[1] is not None:
                if row[1:] != (actual, rate):
                    raise ValueError('settlement replay differs')
            else:
                db.execute(
                    'UPDATE account_orders SET actual=?,rate=? WHERE order_id=?', (actual, rate, order)
                )
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def report(self):
        with closing(self._connect()) as db:
            rows = db.execute(
                'SELECT order_id,resource,units,start,end,actual,rate FROM account_orders ORDER BY order_id'
            ).fetchall()
        orders = []
        planned = actual_total = 0
        for order, resource, units, start, end, actual, rate in rows:
            cost = units * rate if rate is not None else 0
            used_cost = actual * rate if actual is not None else 0
            planned += cost
            actual_total += used_cost
            orders.append(
                {
                    'order': order,
                    'resource': resource,
                    'units': units,
                    'start': start,
                    'end': end,
                    'actual': actual,
                    'rate': rate,
                    'planned_cost': cost,
                    'actual_cost': used_cost,
                }
            )
        return json.loads(
            json.dumps({'planned_cost': planned, 'actual_cost': actual_total, 'orders': orders})
        )
