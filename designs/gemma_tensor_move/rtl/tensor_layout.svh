    // Five sliding layers of 512 rows, then one global layer of 32768.
    function automatic [16:0] layer_rows_offset(input [4:0] id);
        reg [4:0] lane;
        reg [16:0] group_rows;
        begin
            if (id>=12) begin lane=id-12; group_rows=70656; end
            else if (id>=6) begin lane=id-6; group_rows=35328; end
            else begin lane=id; group_rows=0; end
            layer_rows_offset=group_rows+{lane,9'b0};
        end
    endfunction
    function automatic [31:0] row_offset(input [14:0] pos, input ring);
        row_offset=ring ? {13'b0,pos[8:0],10'b0} : {7'b0,pos,10'b0};
    endfunction
