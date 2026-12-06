"""Check four physically independent read streams for the frozen KHH2 model geometry."""

PORTS = 4
ROWS_PER_PORT = 65536
WEIGHT_XORS = ("24a91349", "588fd2c3", "edbff11b", "eca2dde6")
BYTES_PER_PORT = 688 + ROWS_PER_PORT * 680


def validate_ports(counters, calls):
    for port in range(PORTS):
        if (counters[f"bytes{port}"], counters[f"rows{port}"], counters[f"beats{port}"]) != (
            calls * BYTES_PER_PORT, calls * ROWS_PER_PORT, calls * (BYTES_PER_PORT // 16)
        ):
            raise ValueError(f"wrong physical port {port} transfer")
    if counters["bytes"] != PORTS * calls * BYTES_PER_PORT:
        raise ValueError("wrong combined DMA extent")


def validate_staging(line):
    fields = dict(pair.split("=", 1) for pair in line.split()[1:])
    if (fields["ports"] != "4"
            or tuple(fields[f"weight_xor{i}"].lower() for i in range(PORTS)) != WEIGHT_XORS):
        raise ValueError("four fixed Q8 weight partitions differ from the model oracle")
