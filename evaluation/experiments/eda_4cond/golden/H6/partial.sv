module TopModule (
  input clk,
  input rst,
  input valid_i,
  input ready_i,
  input [7:0] data_i,
  output ready_o,
  output valid_o,
  output [7:0] data_o
);

  // TODO: implement valid/ready handshake register (single entry)

endmodule
