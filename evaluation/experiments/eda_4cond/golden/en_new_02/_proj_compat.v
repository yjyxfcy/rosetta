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
	reg [1:0] state;
	always @(posedge clk or posedge rst)
		if (rst)
			state <= 2'd0;
		else if (en)
			case (state)
				2'd0: state <= 2'd1;
				2'd1: state <= 2'd2;
				2'd2: state <= 2'd0;
			endcase
	always @(*) begin
		if (_sv2v_0)
			;
		case (state)
			2'd0: count = 2'd0;
			2'd1: count = 2'd1;
			2'd2: count = 2'd2;
		endcase
	end
	initial _sv2v_0 = 0;
endmodule