interface count_if(input logic clk);
    logic reset;
    logic [3:0] q;
    modport dut(input clk, input reset, output q);
endinterface

module TopModule (count_if.dut c);
    always_ff @(posedge c.clk)
        if (c.reset || c.q == 4'd9) c.q <= 4'd0;
        else c.q <= c.q + 4'd1;
endmodule
