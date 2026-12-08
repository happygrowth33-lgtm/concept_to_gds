// Two-clock proof. sys_clk and head_clk are free inputs: any frequency ratio and any
// phase, including edges in the same step. Properties are checked at every step of the
// global clock. Resets are held inactive; registers start from their initial values.
// Synchronizer metastability is not modeled: a synchronizer flop is a one-cycle delay.
    always @(*) begin assume(sys_resetn); assume(head_resetn); end
    // independent shadows
    reg [1:0] f_s_cmd = 0, f_h_cmd = 0, f_h_ret = 0, f_s_ret = 0;      // handshake counters, modulo 4
    reg [CW-1:0] f_cmd; reg [RW-1:0] f_ret;
    always @(posedge sys_clk) begin
        if (s_cmd_valid && s_cmd_ready) begin f_s_cmd <= f_s_cmd + 2'd1; f_cmd <= s_cmd_data; end
        if (s_retire_valid && s_retire_ready) f_s_ret <= f_s_ret + 2'd1;
    end
    always @(posedge head_clk) begin
        if (h_cmd_valid && h_cmd_ready) f_h_cmd <= f_h_cmd + 2'd1;
        if (h_retire_valid && h_retire_ready) begin f_h_ret <= f_h_ret + 2'd1; f_ret <= h_retire_data; end
    end
    // The head retires only a command it has taken, once.
    always @(*) if (f_h_cmd == f_h_ret) assume(!h_retire_valid);
    wire cmd_flight = s_req != h_ack;        // a command is between the two handshakes
    wire ret_flight = h_rreq != s_rack;
    always @(*) begin
        // B1. Exactly-once delivery, in order: the far side is never ahead and never more than one behind
        assert(f_s_cmd - f_h_cmd == {1'b0, cmd_flight});
        assert(f_h_ret - f_s_ret == {1'b0, ret_flight});
        assert(s_req == f_s_cmd[0] && h_ack == f_h_cmd[0] && h_rreq == f_h_ret[0] && s_rack == f_s_ret[0]);
        // B5. Ready on the sys side means the previous command has fully retired on the sys side
        assert(s_busy == (f_s_cmd != f_s_ret));
        assert(f_h_cmd - f_h_ret <= 2'd1 && f_s_cmd - f_s_ret <= 2'd1);
        if (s_cmd_ready) assert(f_s_cmd == f_h_cmd && f_h_cmd == f_h_ret && f_h_ret == f_s_ret);
        // B2. Payload seen by the receiver is the payload given by the sender
        if (h_cmd_valid) begin assert(cmd_flight); assert(h_cmd_data == f_cmd); end
        if (s_retire_valid) begin assert(ret_flight); assert(s_retire_data == f_ret); end
        // B3. The sender cannot start another transfer (and so cannot change the held payload) while one is in flight
        if (cmd_flight) assert(!s_cmd_ready);
        if (ret_flight) assert(!h_retire_ready);
        if (cmd_flight) assert(cmd_hold == f_cmd);
        if (ret_flight) assert(retire_hold == f_ret);
        // synchronizer chain facts (make the above inductive)
        if (cmd_flight) assert(s_ack_m == h_ack && s_ack_s == h_ack);
        if (cmd_flight && h_req_s == s_req) assert(h_req_m == s_req);
        if (!cmd_flight) assert(h_req_m == s_req && h_req_s == s_req);
        if (!cmd_flight && s_ack_s == h_ack) assert(s_ack_m == h_ack);
        if (ret_flight) assert(h_rack_m == s_rack && h_rack_s == s_rack);
        if (ret_flight && s_rreq_s == h_rreq) assert(s_rreq_m == h_rreq);
        if (!ret_flight) assert(s_rreq_m == h_rreq && s_rreq_s == h_rreq);
        if (!ret_flight && h_rack_s == s_rack) assert(h_rack_m == s_rack);
    end
    // B4. Receiver-side stability: valid and data hold until the handshake, at every global step
    (* gclk *) reg f_gclk;
    reg f_gpast = 0;
    always @(posedge f_gclk) begin
        f_gpast <= 1;
        if (f_gpast) begin
            if ($past(h_cmd_valid) && f_h_cmd == $past(f_h_cmd)) begin assert(h_cmd_valid); assert($stable(h_cmd_data)); end
            if ($past(s_retire_valid) && f_s_ret == $past(f_s_ret)) begin assert(s_retire_valid); assert($stable(s_retire_data)); end
            cover(f_h_cmd == 2 && f_s_ret == 2);                                   // two full round trips
            assert(!(h_cmd_valid && s_retire_valid));                              // serialized: never both directions at once
        end
    end
