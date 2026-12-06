module capacity_dot_tb;
    parameter LANES = 32;
    localparam LEVELS = $clog2(LANES);
    reg clk = 0;
    always #5 clk = !clk;
    reg [LANES*8-1:0] a, b;
    wire signed [15+LEVELS:0] dot;
    capacity_dot #(.LANES(LANES)) dut (.clk(clk), .a(a), .b(b), .dot(dot));
    integer expected[0:255];
    integer fd, i, n, rc;
    reg [2047:0] path;
    initial begin
        if (!$value$plusargs("vectors=%s", path)) $fatal(1, "missing vector path");
        fd = $fopen(path, "r");
        if (!fd) $fatal(1, "unreadable vectors");
        i = 0;
        n = 0;
        while (i < n + LEVELS || !$feof(fd)) begin
            @(negedge clk);
            rc = $fscanf(fd, "%h %h %d", a, b, expected[i]);
            if (rc == 3) n = n + 1;
            else if (rc > 0) $fatal(1, "bad vector");
            @(posedge clk);
            #1;
            if (i >= LEVELS && i - LEVELS < n && $signed(dot) !== expected[i-LEVELS])
                $fatal(1, "index=%0d got=%0d expected=%0d", i-LEVELS, dot, expected[i-LEVELS]);
            i = i + 1;
        end
        if (n != 104) $fatal(1, "missing cases");
        $display("PASS lanes=%0d vectors=%0d latency_edges=%0d", LANES, n, LEVELS+1);
        $finish;
    end
endmodule
