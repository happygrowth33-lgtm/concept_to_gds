// One Q head: P lanes, a registered adder tree and the exact accumulator.
//
// in_valid/in_first/in_last are aligned with k_flat/q_flat. The datapath
// never stalls; invalid cycles are bubbles.
// out_valid pulses for one cycle, 8 + log2(P) edges after the last beat.
`default_nettype none

module qk_head #(
    parameter P     = 8,     // power of two, >= 2
    parameter ACC_W = 91     // 83 + clog2(D)
) (
    input  wire              clk,
    input  wire              rst,
    input  wire              in_valid,
    input  wire              in_first,
    input  wire              in_last,
    input  wire [P*16-1:0]   k_flat,
    input  wire [P*16-1:0]   q_flat,
    output reg               out_valid,
    output reg  [ACC_W-1:0]  out_acc,
    output reg               out_nf
);
    localparam TERM_W = 83;
    localparam LV     = $clog2(P);
    localparam SUM_W  = TERM_W + LV;
    localparam DLY    = 6 + LV;      // lane latency + tree latency

    wire [P-1:0]        lane_nf;
    wire [P*SUM_W-1:0]  leaf_flat;

    genvar p;
    generate
        for (p = 0; p < P; p = p + 1) begin : g_lane
            wire [TERM_W-1:0] term;
            qk_lane u_lane (
                .clk  (clk),
                .k    (k_flat[p*16 +: 16]),
                .q    (q_flat[p*16 +: 16]),
                .nf   (lane_nf[p]),
                .term (term)
            );
            assign leaf_flat[p*SUM_W +: SUM_W] = {{LV{term[TERM_W-1]}}, term};
        end
    endgenerate

    // Heap-ordered binary tree: node i sums children 2i+1 and 2i+2.
    // Indices >= P-1 are leaves. Every node is registered.
    reg [(P-1)*SUM_W-1:0] node_flat;

    genvar i;
    generate
        for (i = 0; i < P - 1; i = i + 1) begin : g_node
            wire [SUM_W-1:0] a;
            wire [SUM_W-1:0] b;
            if (2*i + 1 < P - 1) begin : g_a_node
                assign a = node_flat[(2*i + 1)*SUM_W +: SUM_W];
            end else begin : g_a_leaf
                assign a = leaf_flat[(2*i + 1 - (P - 1))*SUM_W +: SUM_W];
            end
            if (2*i + 2 < P - 1) begin : g_b_node
                assign b = node_flat[(2*i + 2)*SUM_W +: SUM_W];
            end else begin : g_b_leaf
                assign b = leaf_flat[(2*i + 2 - (P - 1))*SUM_W +: SUM_W];
            end
            always @(posedge clk) begin
                node_flat[i*SUM_W +: SUM_W] <= a + b;
            end
        end
    endgenerate

    // Control delay line; index j is j edges after the input cycle.
    reg [DLY:1] cv;
    reg [DLY:1] cf;
    reg [DLY:1] cl;
    reg [DLY:1] cn;

    always @(posedge clk) begin
        if (rst) cv <= {DLY{1'b0}};
        else     cv <= {cv[DLY-1:1], in_valid};
        cf <= {cf[DLY-1:1], in_first};
        cl <= {cl[DLY-1:1], in_last};
        cn <= {cn[DLY-1:1], |lane_nf};
    end

    wire [SUM_W-1:0] root    = node_flat[0 +: SUM_W];
    wire [ACC_W-1:0] sum_ext = {{(ACC_W-SUM_W){root[SUM_W-1]}}, root};

    reg  [ACC_W-1:0] acc;
    reg              nf_acc;
    wire [ACC_W-1:0] acc_n = (cf[DLY] ? {ACC_W{1'b0}} : acc) + sum_ext;
    wire             nf_n  = (cf[DLY] ? 1'b0 : nf_acc) | cn[DLY];

    always @(posedge clk) begin
        out_valid <= 1'b0;
        if (!rst && cv[DLY]) begin
            acc    <= acc_n;
            nf_acc <= nf_n;
            if (cl[DLY]) begin
                out_valid <= 1'b1;
                out_acc   <= acc_n;
                out_nf    <= nf_n;
            end
        end
    end
endmodule

`default_nettype wire
