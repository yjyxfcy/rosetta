module tb;
    logic clk = 0;
    always #5 clk = ~clk;
    counter_if c(clk);
    TopModule u(c);
endmodule
