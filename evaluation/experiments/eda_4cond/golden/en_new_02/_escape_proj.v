module TopModule (
	clk,
	rst,
	en,
	count
);
	reg _sv2v_0;
	input clk;
	input rst;
	input en;
	output reg [1:0] count;
	parameter ZERO = 0;
	parameter ONE = 1;
	parameter TWO = 2;
	reg [1:0] state;
	always @(posedge clk or posedge rst)
		if (rst)
			state <= ZERO;
		else if (en)
			case (state)
				ZERO: state <= ONE;
				ONE: state <= TWO;
				TWO: state <= ZERO;
			endcase
	always @(*) begin
		if (_sv2v_0)
			;
		case (state)
			ZERO: count = 2'd0;
			ONE: count = 2'd1;
			TWO: count = 2'd2;
		endcase
	end
	initial _sv2v_0 = 0;
endmodule