`timescale 1ns/1ps
module RefModule (input clk, input rst, input wr_en, input rd_en,
                 input [7:0] din, output reg [7:0] dout, output reg full,
                 output reg empty);
  reg [7:0] mem [0:7];
  reg [2:0] wr_ptr;
  reg [2:0] rd_ptr;
  reg [3:0] count;
  always @(posedge clk) begin
    if (rst) begin
      wr_ptr <= 3'd0;
      rd_ptr <= 3'd0;
      count  <= 4'd0;
      dout   <= 8'd0;
    end else begin
      case ({wr_en && !full, rd_en && !empty})
        2'b10: begin
          mem[wr_ptr] <= din;
          wr_ptr <= wr_ptr + 3'd1;
          count  <= count + 4'd1;
        end
        2'b01: begin
          dout <= mem[rd_ptr];
          rd_ptr <= rd_ptr + 3'd1;
          count <= count - 4'd1;
        end
        2'b11: begin
          mem[wr_ptr] <= din;
          wr_ptr <= wr_ptr + 3'd1;
          dout <= mem[rd_ptr];
          rd_ptr <= rd_ptr + 3'd1;
        end
        default: ;
      endcase
    end
  end
  always @* begin
    full  = (count == 4'd8);
    empty = (count == 4'd0);
  end
endmodule

module tb;
  reg clk = 0;
  always #5 clk = ~clk;
  reg rst = 1, wr_en = 0, rd_en = 0;
  reg [7:0] din = 0;
  wire [7:0] dout_ref, dout_dut;
  wire full_ref, full_dut, empty_ref, empty_dut;
  integer err = 0, n = 0, i;
  RefModule g(.clk(clk), .rst(rst), .wr_en(wr_en), .rd_en(rd_en), .din(din),
              .dout(dout_ref), .full(full_ref), .empty(empty_ref));
  TopModule  d(.clk(clk), .rst(rst), .wr_en(wr_en), .rd_en(rd_en), .din(din),
              .dout(dout_dut), .full(full_dut), .empty(empty_dut));
  initial begin
    repeat (2) @(posedge clk);
    rst = 0;
    for (i = 0; i < 200; i = i + 1) begin
      @(negedge clk);
      {wr_en, rd_en} = $random;
      din = $random;
      @(posedge clk);
      #1;
      if (dout_ref !== dout_dut) err = err + 1;
      if (full_ref !== full_dut) err = err + 1;
      if (empty_ref !== empty_dut) err = err + 1;
      n = n + 1;
    end
    $display("Mismatches: %0d in %0d samples", err, n);
    $finish(err ? 1 : 0);
  end
endmodule
