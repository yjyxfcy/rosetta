Complete the hardware module below so that it implements the described behavior. Keep `TopModule` and every port exactly as shown, and fill in the internal logic.

Description: Rule 90 is a one-dimensional cellular automaton: the next state of each cell is the XOR of the cell's two current neighbours (left ^ right). Create a 512-cell system (q[511:0]) that advances one time step each clock cycle. The load input indicates the system should be loaded with data[511:0]. The boundaries (q[-1] and q[512]) are both zero.

Our verification flow also requires a concurrent check attached to the module: the temporal statement must be declared as a separate named assertion body and then checked by a concurrent assertion, stating that `q` must not be unknown on any rising clock edge. The delivered module must contain that named assertion body and the concurrent check that uses it.

module TopModule (
  input clk,
  input load,
  input [511:0] data,
  output [511:0] q
);

  // TODO: Rule-90 CA, 512 cells, advance on posedge clk; load when load=1

endmodule
