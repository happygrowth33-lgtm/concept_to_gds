"""Build operator commands from the reviewed wrapper and board-side artifact digests."""
import argparse
import hashlib
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("package", type=Path)
parser.add_argument("generation", choices=("gen1", "gen2", "gen3"))
args = parser.parse_args()
work = Path(__file__).resolve().parent
app = "kv260-head-prefill-dma"
wrapper = f"deploy_{args.generation}.sh"

def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

# Digests from earlier physical head load and module build against target headers.
driver_digests = [
    "269ccb2192f2d1bebca1cde446bacfe26301bb642b84f2fb010671ddd7190567",
    "cb01d2d08ab8d97f94e0a71812fa34eca971317a37a9cc65038ea3e23c58d7ad",
    "958904ab6c5c0381d487107a26dd580681123c4da90063a4b3dbabb2bf1215cf",
    "b72db74e50c8e9dd273053a756650e159e1bc950e37b22d6c96921e4a7e7c3c2",
]
files = [args.package / name for name in (app + ".bit.bin", app + ".dtbo", "shell.json")]
args_str = " ".join([*(digest(path) for path in files), *driver_digests])
print(
    "sudo /bin/bash -ceu 'umask 077; "
    f'wrapper=$(mktemp /root/.kv260-{args.generation}-wrapper.XXXXXXXX); '
    f'install -m 0700 /home/ubuntu/gemma-kv260/dma-evolve-v1/{wrapper} "$wrapper"; '
    f'printf "%s  %s\\n" {digest(work / wrapper)} "$wrapper" | sha256sum -c -; '
    f'exec "$wrapper" {args_str}\'')
