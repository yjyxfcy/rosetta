module TopModule (
	clk,
	we,
	addr,
	wdata,
	rdata
);
	input clk;
	input we;
	input [2:0] addr;
	input [7:0] wdata;
	output wire [7:0] rdata;
endmodule