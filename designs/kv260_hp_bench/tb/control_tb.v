`timescale 1ns/1ps
module control_tb #(parameter ENABLE_ROW = 1'b0);
    reg clk = 0, resetn = 0;
    always #2.5 clk = ~clk;
    reg [11:0] s_axi_awaddr = 0, s_axi_araddr = 0;
    reg [2:0] s_axi_awprot = 0, s_axi_arprot = 0;
    reg [31:0] s_axi_wdata = 0;
    reg [3:0] s_axi_wstrb = 0;
    reg s_axi_awvalid = 0, s_axi_wvalid = 0, s_axi_bready = 0;
    reg s_axi_arvalid = 0, s_axi_rready = 0;
    wire s_axi_awready, s_axi_wready, s_axi_bvalid, s_axi_arready, s_axi_rvalid;
    wire [1:0] s_axi_bresp, s_axi_rresp;
    wire [31:0] s_axi_rdata;
    wire start, mode_dual;
    wire [31:0] base0, len0, base1, len1;
    reg busy = 0, done = 0, fault = 0;
    reg [31:0] cycles = 32'h1234, bytes0 = 32'h5678, bytes1 = 32'h9abc,
               check0 = 32'h76543210, check1 = 32'hfedcba98;
    wire row_mode;
    reg [5:0] blocks = 0;
    wire [6:0] result_index;
    reg [31:0] result_memory [0:79];
    wire [31:0] result_data = result_memory[result_index];
    kv_hp_control #(.ENABLE_ROW(ENABLE_ROW)) dut(.*);

    localparam OK = 2'b00, ERR = 2'b10;
    integer writes = 0, reads = 0, starts = 0, expected_starts = 0;
    reg prev_start = 0;
    always @(posedge clk) begin
        if (resetn && start) begin
            if (prev_start) $fatal(1,"start spanned multiple cycles");
            starts = starts + 1;
        end
        prev_start <= resetn && start;
    end

    task aw(input [11:0] addr, input integer delay);
        begin
            repeat(delay) @(negedge clk);
            s_axi_awaddr = addr;
            s_axi_awvalid = 1;
            @(posedge clk);
            while (!s_axi_awready) @(posedge clk);
            @(negedge clk);
            s_axi_awvalid = 0;
            s_axi_awaddr = 'hx;
        end
    endtask
    task w(input [31:0] data, input [3:0] strb, input integer delay);
        begin
            repeat(delay) @(negedge clk);
            s_axi_wdata = data;
            s_axi_wstrb = strb;
            s_axi_wvalid = 1;
            @(posedge clk);
            while (!s_axi_wready) @(posedge clk);
            @(negedge clk);
            s_axi_wvalid = 0;
            s_axi_wdata = 'hx;
            s_axi_wstrb = 'hx;
        end
    endtask
    task wr(input [11:0] addr, input [31:0] value, input [3:0] strb, input [1:0] response);
        integer awdelay, wdelay;
        begin
            // Cycle through W-first, simultaneous and AW-first.
            awdelay = writes % 3 == 0 ? 3 : 0;
            wdelay = writes % 3 == 2 ? 2 : 0;
            fork
                aw(addr, awdelay);
                w(value, strb, wdelay);
            join
            while (!s_axi_bvalid) @(negedge clk);
            repeat ((writes % 4) + 1) begin
                if (!s_axi_bvalid || s_axi_bresp !== response)
                    $fatal(1,"write addr=%03h value=%08h got=%b expected=%b",addr,value,s_axi_bresp,response);
                if (s_axi_awready || s_axi_wready)
                    $fatal(1,"accepted a new write behind outstanding response");
                @(negedge clk);
            end
            s_axi_bready = 1;
            @(negedge clk);
            s_axi_bready = 0;
            if (s_axi_bvalid) $fatal(1,"duplicate response");
            writes = writes + 1;
        end
    endtask
    task rd(input [11:0] addr, input [31:0] value, input [1:0] response);
        begin
            s_axi_araddr = addr;
            s_axi_arvalid = 1;
            @(posedge clk);
            while (!s_axi_arready) @(posedge clk);
            @(negedge clk);
            s_axi_arvalid = 0;
            s_axi_araddr = 'hx;
            repeat (3) begin
                if (!s_axi_rvalid || s_axi_rresp !== response || s_axi_rdata !== value)
                    $fatal(1,"read addr=%h got=%h/%b expected=%h/%b",addr,s_axi_rdata,s_axi_rresp,value,response);
                @(negedge clk);
            end
            s_axi_rready = 1;
            @(negedge clk);
            s_axi_rready = 0;
            if (s_axi_rvalid) $fatal(1,"duplicate read");
            reads = reads + 1;
        end
    endtask

    // Independent interval oracle expressed with a 64-bit inclusive last address.
    function reachable(input [31:0] addr, input [31:0] n);
        reg [63:0] last_address;
        begin
            last_address = {32'b0,addr} + {32'b0,n} - 1;
            reachable = n >= 16 && n % 16 == 0 && addr % 16 == 0 &&
                        last_address < 64'h80000000;
        end
    endfunction
    task descriptor(input [31:0] a, n, b, m, input dual);
        reg [63:0] last0, last1;
        reg accept;
        begin
            last0 = {32'b0,a} + {32'b0,n} - 1;
            last1 = {32'b0,b} + {32'b0,m} - 1;
            accept = reachable(a,n) && (!dual || (reachable(b,m) &&
                     (last0 < {32'b0,b} || last1 < {32'b0,a})));
            wr(8, dual, 15, OK);
            wr('h0c, a, 15, OK); wr('h10, n, 15, OK);
            wr('h14, b, 15, OK); wr('h18, m, 15, OK);
            wr(0, 1, 15, accept ? OK : ERR);
            expected_starts = expected_starts + accept;
            if (starts != expected_starts) $fatal(1,"descriptor start count mismatch");
        end
    endtask
    integer i;
    reg [31:0] rng = 32'hd583fa30, a, b, n, m;
    initial begin
        repeat (2) @(negedge clk);
        resetn = 1;
        rd(4,ENABLE_ROW ? 32'h4b484331 : 32'h4b484231,OK);
        rd('h30,ENABLE_ROW ? 3 : 1,OK); rd(0,0,OK);
        rd('h1c,cycles,OK); rd('h20,bytes0,OK); rd('h24,bytes1,OK);
        rd('h28,check0,OK); rd('h2c,check1,OK);
        rd('h34,0,ENABLE_ROW ? OK : ERR); rd('h105,0,ERR); rd(2,0,ERR);
        wr(4,123,15,ERR); wr('h30,0,15,ERR); wr('h02,1,15,ERR);
        wr(8,ENABLE_ROW ? 3 : 2,15,ERR); wr(0,0,15,ERR); wr(0,2,15,ERR);
        wr('h0c,32'h4321,3,ERR); rd('h0c,0,OK);
        descriptor(0,0,0,0,0);
        descriptor(0,16,32'hffffffff,0,0);
        descriptor(0,32'h80000000,0,0,0);
        descriptor(32'h7ffffff0,16,0,0,0);
        descriptor(32'h7ffffff0,32,0,0,0);
        descriptor(32'h80000000,16,0,0,0);
        descriptor(32'hfffffff0,32,0,0,0);
        descriptor(1,16,0,0,0);
        descriptor(16,15,0,0,0);
        descriptor(0,64,48,32,1);
        descriptor(0,64,64,32,1);
        descriptor(64,32,0,64,1);
        descriptor(0,64,64,0,1);
        descriptor(0,64,64,33,1);
        busy = 1;
        wr(0,1,15,ERR); wr(8,0,15,ERR);
        wr('h0c,999,15,ERR); wr('h10,999,15,ERR);
        wr('h14,999,15,ERR); wr('h18,999,15,ERR);
        rd(0,1,OK); rd(8,1,OK); rd('h0c,0,OK); rd('h10,64,OK);
        rd('h14,64,OK); rd('h18,33,OK);
        busy = 0;
        done = 1; fault = 1;
        rd(0,6,OK);
        // The handoff cycle masks sticky prior completion before the shell samples start.
        wr(8,0,15,OK);
        fork
            wr(0,1,15,OK);
            begin wait(start); @(negedge clk); rd(0,1,OK); end
        join
        expected_starts = expected_starts + 1;
        done = 0; fault = 0;

        // Reset releases an incomplete split write; stale data must never be committed.
        aw('h0c,0);
        resetn = 0; @(negedge clk); resetn = 1;
        wr('h10,64,15,OK);
        rd('h0c,0,OK); rd('h10,64,OK);
        // An R response is a snapshot even while a live counter changes.
        fork
            rd('h1c,32'h1234,OK);
            begin wait(s_axi_rvalid); @(negedge clk); cycles = 32'habcdef01; end
        join
        rd('h1c,cycles,OK);

        for (i=0; i<80; i=i+1) begin
            rng = rng*32'd1664525 + 32'd1013904223;
            a = {16'd0,rng[15:4],4'd0};
            n = ((rng[20:16] + 1) * 16);
            b = (i % 4 == 0) ? a : a+n;
            m = ((rng[26:21] + 1) * 16);
            case (i % 8)
                0: a = a + 3;
                1: n = 0;
                2: b = 32'hfffffff0;
                3: m = 1;
                default: ;
            endcase
            descriptor(a,n,b,m,i % 3 != 0);
        end
        // Both versions decode the entire 4 KiB CSR page without aliasing.
        rd('h100,0,ERR); rd('h240,0,ERR);
        if (ENABLE_ROW) begin
            for (i=0; i<80; i=i+1)
                result_memory[i] = 32'h8001f710 ^ (32'h01040711 * i);
            wr(8,2,15,OK);
            rd(8,2,OK);
            if (mode_dual || !row_mode) $fatal(1,"row command selected HP1");
            wr('h0c,'h7ffffb00,15,OK);
            wr('h14,'hffffffff,15,OK); wr('h18,1,15,OK);
            wr('h10,1264,15,OK); wr(0,1,15,ERR);
            wr('h10,1296,15,OK); wr(0,1,15,ERR);
            wr('h10,1280,15,OK);
            wr('h0c,'h7ffffb10,15,OK); wr(0,1,15,ERR);
            wr('h0c,'h1001,15,OK); wr(0,1,15,ERR);
            wr('h0c,'h7ffffb00,15,OK); wr(0,1,15,OK);
            expected_starts = expected_starts + 1;
            busy=1; blocks=7; done=0;
            rd('h34,7,OK); rd('h100,0,ERR); wr(8,0,15,ERR);
            busy=0; blocks=19; done=1;
            rd('h100,0,ERR);
            blocks=20; fault=1; rd('h100,0,ERR);
            fault=0;
            // A new configuration does not change the completed row.
            wr(8,0,15,OK);
            for (i=0; i<80; i=i+1)
                rd('h100+i*4,32'h8001f710 ^ (32'h01040711 * i),OK);
            rd('h102,0,ERR); rd('h23d,0,ERR); rd('h240,0,ERR); rd('h500,0,ERR);
            wr('h100,0,15,ERR); wr('h34,0,15,ERR);
            // Rejected commands preserve previous results; an accepted bandwidth command retires them.
            wr(0,2,15,ERR); rd('h100,32'h8001f710,OK);
            wr(0,1,15,OK); expected_starts = expected_starts + 1;
            rd('h100,0,ERR);
        end else begin
            blocks=20; done=1; fault=0;
            rd('h34,0,ERR); rd('h100,0,ERR); rd('h23c,0,ERR);
        end
        if (starts != expected_starts) $fatal(1,"unexpected extra start");
        $display("PASS ENABLE_ROW=%0d CSR writes=%0d reads=%0d accepted starts=%0d",ENABLE_ROW,writes,reads,starts);
        $finish;
    end
    initial begin #1000000; $fatal(1,"testbench timeout"); end
endmodule
