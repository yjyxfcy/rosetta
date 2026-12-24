module TopModule (
  input clk,
  input rst,
  input wr_en,
  input rd_en,
  input [7:0] din,
  output [7:0] dout,
  output full,
  output empty
);

  // TODO: implement synchronous FIFO (depth 8), full/empty flags, FIFO order

endmodule
