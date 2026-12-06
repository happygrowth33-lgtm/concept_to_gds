"""Apply sampling to the pinned ggml tree and an isolated copy of the baseline client."""
from pathlib import Path
import sys
here = Path(__file__).resolve().parent
root = Path(sys.argv[1])
client = Path(sys.argv[2])
file = root/"ggml/src/ggml-cpu/ggml-cpu.c"
def edit(path, changes):
    data=path.read_text()
    for old,new in changes:
        if data.count(old)!=1: raise ValueError(f"source pin mismatch in {path}: {old}")
        data=data.replace(old,new)
    path.write_text(data)
entry='static thread_ret_t ggml_graph_compute_thread(void * data) {'
loop='    for (int node_n = 0; node_n < cgraph->n_nodes &&'
final='''        if (node_n + 1 < cgraph->n_nodes) {
            ggml_barrier(state->threadpool);
        }
    }

    ggml_barrier(state->threadpool);

    return 0;'''
updated='''        if (node_n + 1 < cgraph->n_nodes) {
            ggml_barrier(state->threadpool);
            if (stamps) stamps[node_n+1] = profile_now();
        }
    }

    ggml_barrier(state->threadpool);
    if (stamps) {
        stamps[cgraph->n_nodes] = profile_now();
        GGML_ASSERT(tp->ec == GGML_STATUS_SUCCESS);
        profile_graph(cgraph, stamps, strcmp(phase, "decode") == 0);
        free(stamps);
    }

    return 0;'''
edit(file, [(entry,(here/"profile.inc").read_text()+"\n"+entry),
            (loop,'''    const char *phase = state->ith == 0 ? getenv("GEMMA_PROFILE_PHASE") : NULL;
    uint64_t *stamps = NULL;
    if (phase) {
        stamps = calloc((size_t)cgraph->n_nodes+1, sizeof(*stamps));
        GGML_ASSERT(stamps);
        stamps[0] = profile_now();
    }
'''+loop),(final,updated)])
edit(client, [('    auto prefill_start = Clock::now();',
               '    setenv("GEMMA_PROFILE_PHASE","prefill",1);\n    auto prefill_start = Clock::now();'),
              ('    bool eog = false;', '    setenv("GEMMA_PROFILE_PHASE","decode",1);\n    bool eog = false;')])
