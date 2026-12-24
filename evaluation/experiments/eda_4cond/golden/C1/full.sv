interface combo_if(input logic clk);
    logic rst;
    logic a;
    logic b;
    logic cin;
    logic [3:0] q;
    logic sum;
    logic cout;
    modport dut(input clk, input rst, input a, input b, input cin,
                output q, output sum, output cout);
endinterface

module TopModule (combo_if.dut d);
    always_ff @(posedge d.clk)
        if (d.rst) d.q <= 4'd0;
        else d.q <= (d.q == 4'd9) ? 4'd0 : d.q + 4'd1;

    always_comb begin
        {d.cout, d.sum} = d.a + d.b + d.cin;
    end
endmodule
