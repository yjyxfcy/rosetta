module TopModule (
	clk,
	rst,
	valid_i,
	ready_i,
	data_i,
	ready_o,
	valid_o,
	data_o
);
	reg _sv2v_0;
	input wire clk;
	input wire rst;
	input wire valid_i;
	input wire ready_i;
	input wire [7:0] data_i;
	output reg ready_o;
	output reg valid_o;
	output reg [7:0] data_o;
	reg full;
	reg [7:0] data;
	always @(posedge clk)
		if (rst) begin
			full <= 1'b0;
			data <= 8'd0;
		end
		else if (full && ready_i)
			full <= 1'b0;
		else if (!full && valid_i) begin
			data <= data_i;
			full <= 1'b1;
		end
	always @(*) begin
		if (_sv2v_0)
			;
		ready_o = !full;
		valid_o = full;
		data_o = data;
	end
	initial _sv2v_0 = 0;
endmodule