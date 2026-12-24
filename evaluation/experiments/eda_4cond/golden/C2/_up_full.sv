interface fsm_if(input logic clk);
    logic in;
    logic areset;
    logic out;
    modport dut(input clk, input in, input areset, output out);
endinterface
module TopModule (fsm_if.dut f);

  parameter A = 0, B = 1, C = 2, D = 3;
  logic [1:0] state;
  logic [1:0] next;

  always_comb begin
    case (state)
      A: next = f.in ? B : A;
      B: next = f.in ? B : C;
      C: next = f.in ? D : A;
      D: next = f.in ? B : C;
    endcase
  end

  always_ff @(posedge f.clk, posedge f.areset) begin
    if (f.areset) state <= A;
    else state <= next;
  end

  assign f.out = (state == D);

endmodule