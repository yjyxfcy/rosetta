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
	input clk;
	input rst;
	input valid_i;
	input ready_i;
	input [7:0] data_i;
	output wire ready_o;
	output wire valid_o;
	output wire [7:0] data_o;
endmodule