module TopModule (
  input logic clk,
  input logic rst,
  input logic valid_i,
  input logic ready_i,
  input logic [7:0] data_i,
  output logic ready_o,
  output logic valid_o,
  output logic [7:0] data_o
);

  logic full;
  logic [7:0] data;

  always_ff @(posedge clk) begin
    if (rst) begin
      full <= 1'b0;
      data <= 8'd0;
    end else if (full && ready_i) begin
      full <= 1'b0;
    end else if (!full && valid_i) begin
      data <= data_i;
      full <= 1'b1;
    end
  end

  always_comb begin
    ready_o = !full;
    valid_o = full;
    data_o  = data;
  end

endmodule
