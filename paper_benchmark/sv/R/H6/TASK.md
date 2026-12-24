Complete the hardware module below so that it implements the described behavior. Keep `TopModule` and every port exactly as shown, and fill in the internal logic.

Description: Build a single-entry pipeline register using a valid/ready handshake. Upstream asserts valid_i with data_i; this stage asserts ready_o only when it is empty and can accept data. It asserts valid_o when it holds valid data, and drives data_o with that data. When downstream asserts ready_i and this stage holds valid data, the stage is emptied on the next rising edge of clk. rst is active-high synchronous and clears the stage.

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
