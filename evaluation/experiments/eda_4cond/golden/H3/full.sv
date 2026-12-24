module TopModule (
  input logic clk,
  input logic rst,
  input logic wr_en,
  input logic rd_en,
  input logic [7:0] din,
  output logic [7:0] dout,
  output logic full,
  output logic empty
);

  logic [7:0] mem [0:7];
  logic [2:0] wr_ptr;
  logic [2:0] rd_ptr;
  logic [3:0] count;

  always_ff @(posedge clk) begin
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

  always_comb begin
    full  = (count == 4'd8);
    empty = (count == 4'd0);
  end

endmodule
