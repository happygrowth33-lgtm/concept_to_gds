"""Deterministic command-level model of an SSD/NPU chiplet system."""
from collections import deque
from dataclasses import dataclass
import json
from pathlib import Path


@dataclass(frozen=True)
class Command:
    tag: int
    arrival: int
    kind: str
    first: int
    count: int
    query: tuple = (0,) * 8
    threshold: int = 0


class Link:
    """Full-duplex serialization, propagation and bounded in-flight credits."""

    def __init__(self, contract):
        self.width = contract["link_bytes_per_cycle_per_direction"]
        self.latency = contract["link_latency_cycles"]
        self.credits = contract["link_credits_per_direction"]
        self.pending = deque()
        self.free_at = 0
        self.payload = 0

    def send(self, cycle, message, size):
        if len(self.pending) >= self.credits:
            return False
        finish = max(self.free_at, cycle) + (size + self.width - 1) // self.width
        self.pending.append((finish + self.latency, message))
        self.free_at = finish
        self.payload += size
        return True

    def receive(self, cycle):
        if self.pending and self.pending[0][0] <= cycle:
            return self.pending.popleft()[1]
        return None

    def reset(self, cycle):
        self.pending.clear()
        self.free_at = cycle


def run(contract, commands, media, reset_cycle=None):
    forward, reverse = Link(contract), Link(contract)
    arrivals = deque(commands)
    reads, filters = deque(), deque()
    completed = []
    active = operation = buffered = compute = None
    issued = returned = 0
    matches = []

    def complete(command, cycle, status, payload=None):
        completed.append({"tag": command.tag, "kind": command.kind, "cycle": cycle,
                          "status": status, "payload": payload})

    for cycle in range(contract["max_cycles"]):
        if cycle == reset_cycle:
            if active:
                complete(active, cycle, "link_reset")
            active = buffered = compute = None
            forward.reset(cycle)
            reverse.reset(cycle)

        while arrivals and arrivals[0].arrival == cycle:
            cmd = arrivals.popleft()
            (reads if cmd.kind == "read" else filters).append(cmd)

        if active is None and filters:
            active = filters.popleft()
            issued = returned = 0
            matches = []

        reply = reverse.receive(cycle)
        if reply is not None:
            tag, index, score = reply
            if active is None or tag != active.tag or index != active.first + returned:
                raise RuntimeError("unexpected completion at controller")
            returned += 1
            if score is not None:
                matches.append([index, score])
            if returned == active.count:
                complete(active, cycle, "ok", matches)
                active = None

        if compute and cycle >= compute[0]:
            _, tag, index, score = compute
            if reverse.send(cycle, (tag, index, score), 8 if score is not None else 4):
                compute = None
        if compute is None and (request := forward.receive(cycle)) is not None:
            tag, index, query, vector, threshold = request
            total = 0
            for lane in range(8):
                delta = query[lane] - vector[lane]
                total += -delta if delta < 0 else delta
            compute = (cycle + contract["compute_cycles_per_record"], tag, index,
                       total if total <= threshold else None)

        if operation and cycle >= operation[0]:
            _, command, index = operation
            if command.kind == "read":
                complete(command, cycle, "ok", [list(media[index])])
            elif active and active.tag == command.tag:
                buffered = (command.tag, index, command.query, media[index], command.threshold)
            operation = None
        if buffered and forward.send(cycle, buffered, 24):
            buffered = None

        if operation is None:
            service = cycle + contract["media_service_cycles"]
            if reads:
                command = reads.popleft()
                operation = (service, command, command.first)
            elif active and issued < active.count and buffered is None:
                operation = (service, active, active.first + issued)
                issued += 1

        if len(completed) == len(commands):
            return completed, {"forward_bytes": forward.payload, "return_bytes": reverse.payload}
    raise RuntimeError("command deadline exceeded")


def verify(contract, commands, media, completed, aborted_tag=None):
    expected = {command.tag: command for command in commands}
    observed = {}
    for entry in completed:
        tag = entry["tag"]
        if tag not in expected or tag in observed:
            raise ValueError(f"unexpected or duplicate completion {tag}")
        command = expected[tag]
        data = media[command.first:command.first + command.count]
        if tag == aborted_tag:
            status, payload = "link_reset", None
        elif command.kind == "read":
            status, payload = "ok", [list(vector) for vector in data]
        else:
            distances = [sum(abs(a - b) for a, b in zip(command.query, vector)) for vector in data]
            status = "ok"
            payload = [[command.first + i, score] for i, score in enumerate(distances)
                       if score <= command.threshold]
        if (entry["kind"], entry["status"], entry["payload"]) != (command.kind, status, payload):
            raise ValueError(f"incorrect completion {tag}")
        elapsed = entry["cycle"] - command.arrival
        if not 0 < elapsed <= contract[f"{command.kind}_latency_max_cycles"]:
            raise ValueError(f"latency contract failed for {tag}: {elapsed} cycles")
        observed[tag] = elapsed
    if observed.keys() != expected.keys():
        raise ValueError("missing completion")
    return observed


def main():
    contract = json.loads(Path(__file__).with_name("contract.json").read_text())
    media = [tuple([i % 9 - 4] * 8) for i in range(24)]
    commands = [
        Command(10, 0, "filter", 0, 16, threshold=8),
        Command(20, 2, "read", 4, 1),
        Command(21, 8, "read", 7, 1),
        Command(22, 17, "read", 9, 1),
        Command(11, 21, "filter", 16, 8, threshold=8),
    ]
    result = {}
    for name, reset, aborted in (("mixed", None, None), ("chiplet_reset", 18, 10)):
        completed, link = run(contract, commands, media, reset_cycle=reset)
        result[name] = {"latency_cycles": verify(contract, commands, media, completed, aborted),
                        "completions": completed, "link": link}
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
