"""Run all five experiments in isolated local service processes."""

import json
import subprocess
import sys
import os
import time
import socket
from pathlib import Path

import requests


ROOT = Path(__file__).resolve().parent
LOG = ROOT / 'logs'
LOG.mkdir(exist_ok=True)

processes = {}
handles = {}
results = []

state = ROOT / 'primary_state.json'
backup = state.read_bytes() if state.exists() else None


def call(port, path, method='GET', data=None):
    response = requests.request(
        method,
        f'http://127.0.0.1:{port}{path}',
        json=data,
        timeout=10
    )
    response.raise_for_status()
    return response.json()


def start(name, port):
    handle = open(
        LOG / f'{name}.log',
        'a',
        encoding='utf-8'
    )

    handles[name] = handle

    processes[name] = subprocess.Popen(
        [sys.executable, '-u', str(ROOT / f'{name}.py')],
        cwd=ROOT,
        stdout=handle,
        stderr=subprocess.STDOUT,
        env={
            **os.environ,
            'PYTHONIOENCODING': 'utf-8'
        }
    )

    for _ in range(100):
        if processes[name].poll() is not None:
            raise RuntimeError(f'{name} exited; inspect logs')

        try:
            call(port, '/health')
            return
        except requests.RequestException:
            time.sleep(0.1)

    raise RuntimeError(f'{name} did not start')


def stop(name):
    p = processes.pop(name)
    p.terminate()

    try:
        p.wait(timeout=5)
    except subprocess.TimeoutExpired:
        p.kill()
        p.wait()

    handles.pop(name).close()


def record(message):
    print(message, flush=True)

    with open(
        LOG / 'experiments.log',
        'a',
        encoding='utf-8'
    ) as f:
        f.write(message + '\n')


def order(label, source, version, price):
    t = time.monotonic()

    value = call(
        5003,
        '/orders',
        'POST',
        {
            'product_id': 1,
            'quantity': 1
        }
    )

    elapsed = time.monotonic() - t

    record(
        f'{label}: {json.dumps(value)} '
        f'elapsed={elapsed:.3f}s'
    )

    actual = (
        value['catalog_source'],
        value['catalog_version'],
        value['unit_price']
    )

    expected = (source, version, price)

    assert actual == expected, (
        f'Expected {expected}, received {actual}'
    )

    results.append(
        (label, source, version, price, 'PASS')
    )


if __name__ == '__main__':

    # Check that all required ports are available.
    for port in (5001, 5002, 5003):
        with socket.socket() as sock:
            if sock.connect_ex(('127.0.0.1', port)) == 0:
                raise SystemExit(
                    f'Port {port} is busy. '
                    'Stop existing services first.'
                )

    # Clear previous logs.
    for name in (
        'catalog_primary',
        'catalog_replica',
        'orders',
        'experiments'
    ):
        (LOG / f'{name}.log').write_text(
            '',
            encoding='utf-8'
        )

    try:
        state.unlink(missing_ok=True)

        start('catalog_replica', 5002)
        start('catalog_primary', 5001)
        start('orders', 5003)

        # Prepare the initial product.
        record(
            'Setup: ' + json.dumps(
                call(
                    5001,
                    '/products/1',
                    'PUT',
                    {
                        'price': 450000,
                        'mode': 'sync'
                    }
                )
            )
        )

        # Experiment 1: Normal operation.
        order(
            '1 Normal operation',
            'primary',
            2,
            450000
        )

        # Experiment 2: Primary stopped.
        stop('catalog_primary')

        order(
            '2 Primary stopped',
            'replica',
            2,
            450000
        )

        # Experiment 3: Recovery.
        start('catalog_primary', 5001)

        order(
            '3 Recovery',
            'primary',
            2,
            450000
        )

        # Experiment 4: Slow primary.
        record(
            'Slow primary configured: ' + json.dumps(
                call(
                    5001,
                    '/admin/delay',
                    'POST',
                    {'seconds': 3}
                )
            )
        )

        order(
            '4 Slow primary',
            'replica',
            2,
            450000
        )

        record(
            'Primary still running: ' + json.dumps(
                call(5001, '/health')
            )
        )

        # Reset the response delay.
        call(
            5001,
            '/admin/delay',
            'POST',
            {'seconds': 0}
        )

        # Experiment 5: Stale replica.
        record(
            'Async update (5s delay): ' + json.dumps(
                call(
                    5001,
                    '/products/1',
                    'PUT',
                    {
                        'price': 400000,
                        'mode': 'async'
                    }
                )
            )
        )

        stop('catalog_primary')

        order(
            '5 Stale replica',
            'replica',
            2,
            450000
        )

        record('All five experiments passed.')

    except Exception as error:
        record(f'EXPERIMENT FAILED: {error}')
        raise

    finally:

        # Stop all remaining services.
        for name in list(processes):
            stop(name)

        # Restore the original primary state.
        if backup is None:
            state.unlink(missing_ok=True)
        else:
            state.write_bytes(backup)

        # Create one combined log.
        with open(
            LOG / 'combined.log',
            'w',
            encoding='utf-8'
        ) as f:

            for name in (
                'experiments',
                'catalog_primary',
                'catalog_replica',
                'orders'
            ):
                log_file = LOG / f'{name}.log'

                f.write(f'\n=== {name} ===\n')

                if log_file.exists():
                    f.write(
                        log_file.read_text(
                            encoding='utf-8',
                            errors='replace'
                        )
                    )

        # Generate the results table.
        table = (
            '| Experiment | Source | Version | Price | Result |\n'
            '|---|---|---|---|---|\n'
        )

        table += ''.join(
            '| ' + ' | '.join(map(str, row)) + ' |\n'
            for row in results
        )

        (ROOT / 'RESULTS.md').write_text(
            table,
            encoding='utf-8'
        )
