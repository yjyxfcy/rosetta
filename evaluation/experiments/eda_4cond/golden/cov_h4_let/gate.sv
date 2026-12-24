module tb;
    logic clk = 0;
    always #5 clk = ~clk;
    regfile_if r(clk);
    TopModule u(r);
    initial begin
        repeat (4) @(posedge clk);
        $display("GATE_OK");
        $finish;
    end
endmodule
