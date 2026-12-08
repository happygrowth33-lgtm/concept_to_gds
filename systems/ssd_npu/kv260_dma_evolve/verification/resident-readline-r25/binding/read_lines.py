"""Check the staged board-to-transport parameter path and its frozen protocol benches."""
import hashlib
import subprocess
import tempfile
from pathlib import Path

TESTS = '6ff4c4c2722a0c18ddd1423c4e540c2abb2f7c51'
HERE = Path(__file__).resolve().parent


def verify(stage):
    stage = stage.resolve()
    rtl = stage / 'rtl'
    top = rtl/'gemma_resident_top.v'
    decoder = next(rtl.glob('*_gemma_decoder_kv260.sv'))
    system = next(rtl.glob('*_gemma_decoder_system.sv'))
    scheduler = next(rtl.glob('*_gemma_decoder.v'))
    transport = next(rtl.glob('*_gemma_tensor_axi.sv'))
    summaries = {}
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        hierarchy = work/'board_params.sv'
        hierarchy.write_text("""module board_params;
    gemma_resident_top board();
    initial begin
        if (board.decoder.READ_LINES !== 1 || board.decoder.system.READ_LINES !== 1 ||
            board.decoder.system.transport.READ_LINES !== 1 ||
            $size(board.decoder.system.transport.lines.data) != 32 ||
            $bits(board.decoder.system.transport.lines.data[0]) != 128)
            $fatal(1,"READ_LINES propagation");
        $display("PASS board.decoder.system.transport READ_LINES=1, 32 x 128-bit store");
    end
endmodule
""")
        def simulate(name, sources, partial=False):
            image = work/(name+'.vvp')
            # The hierarchy probe elaborates the actual wrapper, decoder, system and transport.
            # Unrelated children are omitted; the two protocol benches compile without -i.
            args = ['iverilog', '-g2012', *(['-i'] if partial else []), '-s', name,
                    '-I', stage/'include', '-o', image, *sources]
            compiled = subprocess.run(args, cwd=work, text=True, capture_output=True)
            if compiled.returncode:
                raise ValueError('read-line '+name+' elaboration failed: '+compiled.stderr[-1000:])
            proc = subprocess.run(['vvp', image], cwd=stage/'memory', text=True,
                                  capture_output=True, timeout=30)
            passes = [row for row in proc.stdout.splitlines() if row.startswith('PASS ')]
            if proc.returncode or len(passes) != 1 or 'ERROR:' in proc.stdout:
                raise ValueError('read-line '+name+' failed: '+(proc.stdout+proc.stderr)[-1000:])
            summaries[name] = passes[0]

        simulate('board_params',[top,decoder,system,transport,hierarchy],partial=True)
        benches = {}
        for bench, source in [('transport_tb',transport),('ranges_tb',scheduler)]:
            name = bench+'.sv'
            blob = subprocess.check_output(['git','show',f'{TESTS}:designs/gemma_decoder/tb/readline/{name}'],cwd=HERE)
            path = work/name
            path.write_bytes(blob)
            benches[name] = hashlib.sha256(blob).hexdigest()
            simulate(bench,[source,path])
    return {'bench_commit':TESTS, 'bench_sha256':benches, 'checks':summaries}
