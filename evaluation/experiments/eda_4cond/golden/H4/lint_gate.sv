module tb;
    logic clk = 0;
    always #5 clk = ~clk;
    regfile_if r(clk);
    TopModule u(r);
endmodule
