Complete the hardware module below so that it implements the described behavior. Keep `TopModule` and every port exactly as shown, and fill in the internal logic.

Description: Build a synchronous FIFO with depth 8 and 8-bit data. Write data on each rising edge of clk when wr_en is high and the FIFO is not full; read data when rd_en is high and the FIFO is not empty. Data is read in the same order it was written (FIFO order). Drive full high when all 8 entries hold data, and empty high when no entries hold data. rst is active-high synchronous and clears the FIFO.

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
