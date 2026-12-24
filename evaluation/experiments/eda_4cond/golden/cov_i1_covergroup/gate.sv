module tb;
    logic clk = 0;
    always #5 clk = ~clk;
    counter_if c(clk);
    TopModule u(c);
    initial begin
        repeat (4) @(posedge clk);
        $display("GATE_OK");
        $finish;
    end
endmodule
