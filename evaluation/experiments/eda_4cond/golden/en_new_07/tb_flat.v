`timescale 1ns/1ps
module RefModule (input clk, input [7:0] addr, input areset,
                  output reg valid, output reg [3:0] hits);
  wire hit = (addr == 8'h10) | (addr == 8'h11) |
             ((addr >= 8'h20) & (addr <= 8'h2F)) |
             ((addr >= 8'h80) & (addr <= 8'h8F));
  always @(posedge clk or posedge areset) begin
    if (areset) begin
      valid <= 1'b0;
      hits  <= 4'd0;
    end else begin
      valid <= hit;
      if (hit) hits <= hits + 4'd1;
    end
  end
endmodule

module tb;
  reg clk = 0;
  always #5 clk = ~clk;
  reg [7:0] addr = 0;
  reg areset = 1;
  wire valid_ref, valid_dut;
  wire [3:0] hits_ref, hits_dut;
  integer err = 0, n = 0;
  RefModule g(.clk(clk), .addr(addr), .areset(areset),
              .valid(valid_ref), .hits(hits_ref));
  TopModule  d(.clk(clk), .addr(addr), .areset(areset),
               .valid(valid_dut), .hits(hits_dut));
  initial begin
    repeat (3) @(posedge clk);
    areset = 0;
    // Walk the boundaries deliberately: window edges are where a hand-expanded
    // comparison most often disagrees with the declared set.
    addr = 8'h0F; #7; addr = 8'h10; #7; addr = 8'h11; #7; addr = 8'h12; #7;
    addr = 8'h1F; #7; addr = 8'h20; #7; addr = 8'h2F; #7; addr = 8'h30; #7;
    addr = 8'h7F; #7; addr = 8'h80; #7; addr = 8'h8F; #7; addr = 8'h90; #7;
    repeat (200) begin
      @(negedge clk);
      addr = $random;
      @(posedge clk);
      @(negedge clk);
      n = n + 1;
      if (valid_ref !== valid_dut || hits_ref !== hits_dut) err = err + 1;
    end
    $display("Mismatches: %0d in %0d samples", err, n);
    $finish(err ? 1 : 0);
  end
endmodule
