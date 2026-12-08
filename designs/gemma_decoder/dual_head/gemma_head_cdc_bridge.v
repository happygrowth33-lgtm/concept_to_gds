`default_nettype none
// Option, not integrated: command/retire bridge between the 125 MHz scheduler clock (sys)
// and a 200 MHz head clock. One serialized command out, one retirement back.
//
// Each direction uses a two-phase toggle. Only the two toggle bits and their two
// acknowledge bits cross clock domains, each through a two-flop synchronizer. The
// payload is held in source-clock registers from the toggle until the far side has
// taken it, so the receiving domain reads registers that are not changing
// (constrain those paths with set_max_delay -datapath_only).
//
// Reset: both resets must be asserted together, each for at least three cycles of its
// own clock, and the head must be reset with head_resetn. A reset of one side alone
// is not supported.
module gemma_head_cdc_bridge #(parameter CW=242, RW=125) (
    input  wire sys_clk, sys_resetn,
    input  wire s_cmd_valid, output wire s_cmd_ready, input wire [CW-1:0] s_cmd_data,
    output wire s_retire_valid, input wire s_retire_ready, output wire [RW-1:0] s_retire_data,
    input  wire head_clk, head_resetn,
    output wire h_cmd_valid, input wire h_cmd_ready, output wire [CW-1:0] h_cmd_data,
    input  wire h_retire_valid, output wire h_retire_ready, input wire [RW-1:0] h_retire_data
);
    // ---- sys domain
    (* DONT_TOUCH="TRUE" *) reg s_req = 0, s_rack = 0;
    reg s_busy = 0;                       // from command accept until its retirement is taken on the sys side
    (* DONT_TOUCH="TRUE" *) reg [CW-1:0] cmd_hold;
    (* ASYNC_REG="TRUE", DONT_TOUCH="TRUE" *) reg s_ack_m = 0, s_ack_s = 0, s_rreq_m = 0, s_rreq_s = 0;
    // ---- head domain
    (* DONT_TOUCH="TRUE" *) reg h_ack = 0, h_rreq = 0;
    (* DONT_TOUCH="TRUE" *) reg [RW-1:0] retire_hold;
    (* ASYNC_REG="TRUE", DONT_TOUCH="TRUE" *) reg h_req_m = 0, h_req_s = 0, h_rack_m = 0, h_rack_s = 0;

    assign s_cmd_ready    = sys_resetn && !s_busy && s_req == s_ack_s;
    assign s_retire_valid = sys_resetn && s_rreq_s != s_rack;
    assign s_retire_data  = retire_hold;
    assign h_cmd_valid    = head_resetn && h_req_s != h_ack;
    assign h_cmd_data     = cmd_hold;
    assign h_retire_ready = head_resetn && h_rreq == h_rack_s;

    always @(posedge sys_clk) begin
        s_ack_m <= h_ack;  s_ack_s <= s_ack_m;
        s_rreq_m <= h_rreq; s_rreq_s <= s_rreq_m;
        if (!sys_resetn) begin
            s_req <= 0; s_rack <= 0; s_busy <= 0; s_ack_m <= 0; s_ack_s <= 0; s_rreq_m <= 0; s_rreq_s <= 0;
        end else begin
            if (s_cmd_valid && s_cmd_ready) begin cmd_hold <= s_cmd_data; s_req <= !s_req; s_busy <= 1; end
            if (s_retire_valid && s_retire_ready) begin s_rack <= s_rreq_s; s_busy <= 0; end
        end
    end
    always @(posedge head_clk) begin
        h_req_m <= s_req;  h_req_s <= h_req_m;
        h_rack_m <= s_rack; h_rack_s <= h_rack_m;
        if (!head_resetn) begin
            h_ack <= 0; h_rreq <= 0; h_req_m <= 0; h_req_s <= 0; h_rack_m <= 0; h_rack_s <= 0;
        end else begin
            if (h_cmd_valid && h_cmd_ready) h_ack <= h_req_s;
            if (h_retire_valid && h_retire_ready) begin retire_hold <= h_retire_data; h_rreq <= !h_rreq; end
        end
    end
`ifdef FORMAL
`include "bridge_props.vh"
`endif
endmodule
`default_nettype wire
