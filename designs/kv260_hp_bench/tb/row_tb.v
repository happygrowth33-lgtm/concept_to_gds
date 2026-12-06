`timescale 1ns/1ps
module row_tb;
    reg clk=0, resetn=0, start=0, stream_valid=0;
    reg [127:0] stream_data=0;
    reg [6:0] result_index=0;
    wire stream_ready;
    wire [5:0] blocks;
    wire signed [31:0] result_data;
    kv_row_accel dut(.*);
    always #5 clk = !clk;

    integer count, row, block, lane, i, seed=260, accepted=0, stalls=0;
    reg signed [7:0] x[0:31], y[0:31];
    reg [127:0] data[0:3];
    integer expected[0:79];

    always @(posedge clk) begin
        if (resetn && stream_valid && stream_ready) accepted = accepted + 1;
        if (resetn && stream_valid && !stream_ready) stalls = stalls + 1;
    end

    task launch;
        begin
            @(negedge clk); start=1;
            @(negedge clk); start=0;
            #1;
            if (blocks !== 0 || result_data !== 0) $fatal(1,"new row exposed stale data");
        end
    endtask

    task send(input [127:0] beat, input integer idle);
        begin
            if (idle != 0) begin
                stream_valid=0; stream_data=~beat;
                repeat (idle) @(negedge clk);
            end
            stream_valid=1; stream_data=beat;
            do @(posedge clk); while (!stream_ready);
            @(negedge clk); stream_valid=0;
        end
    endtask

    initial begin
        repeat (4) @(negedge clk);
        resetn=1;
        #1;
        if (stream_ready !== 0 || blocks !== 0) $fatal(1,"unexpected reset state");
        // Start a new row while a partial input and a previous result may be pending.
        launch();
        for (i=0; i<7; i=i+1) send(128'h8bad_f00d_0011_2233_4455_6677_8899_aabb,0);
        for (row=0; row<2; row=row+1) begin
            launch();
            count = accepted;
            for (block=0; block<20; block=block+1) begin
                for (i=0; i<4; i=i+1) begin
                    expected[4*block+i]=0; data[i]=0;
                end
                for (i=0; i<32; i=i+1) begin
                    if (row==0 && block==0) begin x[i]=-128; y[i]=-128; end
                    else if (row==0 && block==19) begin x[i]=-128; y[i]=127; end
                    else begin x[i]=$random(seed); y[i]=$random(seed); end
                    lane=(i%8)/2;
                    expected[4*block+lane] = expected[4*block+lane] + x[i]*y[i];
                    data[i/16][8*(i%16)+:8]=x[i];
                    data[2+i/16][8*(i%16)+:8]=y[i];
                end
                for (i=0; i<4; i=i+1) send(data[i],row==0 ? 0 : (block+i)%4);
            end
            while (blocks !== 6'd20) @(negedge clk);
            if (stream_ready !== 0 || accepted-count != 80) $fatal(1,"row length/handshake");
            for (i=0; i<128; i=i+1) begin
                result_index=i; #1;
                if (i<80 && result_data !== expected[i])
                    $fatal(1,"row=%0d word=%0d received=%0d expected=%0d",row,i,result_data,expected[i]);
                if (i>=80 && result_data !== 0) $fatal(1,"out-of-bounds result");
            end
        end
        $display("PASS KHC1 adapter: 2 complete rows, 160 exact partials, abandoned 7-beat row; input stalls=%0d",stalls);
        $finish;
    end
    initial begin repeat (4000) @(posedge clk); $fatal(1,"deadlock"); end
endmodule
