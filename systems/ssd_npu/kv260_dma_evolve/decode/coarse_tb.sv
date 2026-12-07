module coarse_tb;
    reg clk=0, resetn=0, valid_in=0, ready_out=0;
    reg [159:0] weight_high5;
    reg [255:0] activation;
    reg signed [15:0] negative_tail, positive_tail;
    wire ready_in,valid_out;
    wire signed [31:0] lower_dot,upper_dot;
    coarse5_dot dut(.*);
    always #1 clk=~clk;
    localparam MAX=5200;
    reg [159:0] w[0:MAX-1];reg [255:0] x[0:MAX-1];
    integer neg[0:MAX-1],pos[0:MAX-1],lo[0:MAX-1],hi[0:MAX-1];
    integer count=0,received=0,sent=0,ticks=0,stalls=0,mode=0,fd,rc;
    initial begin
        if (!$value$plusargs("mode=%d",mode))mode=0;
        fd=$fopen("vectors.txt","r");if (!fd)$fatal(1,"no vectors");
        while (!$feof(fd))begin
            rc=$fscanf(fd,"%h %h %d %d %d %d\n",w[count],x[count],neg[count],pos[count],lo[count],hi[count]);
            if(rc==6)count=count+1;
        end
        repeat(3)@(negedge clk);
        resetn=1;
        while(received<count && ticks<2*count+32)begin
            ready_out=mode==0 || ((ticks*17+9)%23>4);
            valid_in=sent<count && (mode==0 || ((ticks*11+3)%37>3));
            if(sent<count)begin weight_high5=w[sent];activation=x[sent];negative_tail=neg[sent];positive_tail=pos[sent];end
            @(posedge clk);
            if(ready_out&&valid_out)begin
                if(lower_dot!==lo[received]||upper_dot!==hi[received])
                    $fatal(1,"bad dot bounds %d %d %d expected %d %d",received,lower_dot,upper_dot,lo[received],hi[received]);
                received=received+1;
            end
            if(valid_in&&ready_in)sent=sent+1;
            if(valid_out&&!ready_out)stalls=stalls+1;
            @(negedge clk);ticks=ticks+1;
        end
        if(received!=count || sent!=count || (mode==0 && ticks!=count+3))$fatal(1,"missing results");
        $display("PASS mode=%0d inputs=%0d outputs=%0d cycles=%0d output_stalls=%0d",mode,sent,received,ticks,stalls);
        $finish;
    end
endmodule
