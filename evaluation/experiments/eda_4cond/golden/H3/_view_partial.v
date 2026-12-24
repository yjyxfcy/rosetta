module TopModule (
	clk,
	rst,
	wr_en,
	rd_en,
	din,
	dout,
	full,
	empty
);
	input clk;
	input rst;
	input wr_en;
	input rd_en;
	input [7:0] din;
	output wire [7:0] dout;
	output wire full;
	output wire empty;
endmodule