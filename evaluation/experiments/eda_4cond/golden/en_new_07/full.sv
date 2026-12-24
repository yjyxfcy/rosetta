module TopModule (
  input logic clk,
  input logic [7:0] addr,
  input logic areset,
  output logic valid,
  output logic [3:0] hits
);

  wire hit = addr inside {8'h10, 8'h11, [8'h20:8'h2F], [8'h80:8'h8F]};

  always_ff @(posedge clk or posedge areset) begin
    if (areset) begin
      valid <= 1'b0;
      hits  <= 4'd0;
    end else begin
      valid <= hit;
      if (hit) hits <= hits + 4'd1;
    end
  end

endmodule
