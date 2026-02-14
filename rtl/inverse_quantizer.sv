// ============================================================================
// inverse_quantizer.sv — AV1 Inverse Quantizer (Dequantization)
// ============================================================================
//
// This module dequantizes a 4x4 block of quantized coefficients using the
// AV1 inverse quantization formula:
//
//   dequant = qcoeff * quant
//
// where:
//   qcoeff = signed quantized coefficient (QOUT_WIDTH bits)
//   quant  = unsigned quantizer step size from ROM (QUANT_W bits)
//
// ROM tables (2 total):
//   DC_QUANT_ROM[0:255] — AV1 DC quantizer step sizes
//   AC_QUANT_ROM[0:255] — AV1 AC quantizer step sizes
//
// Pipeline (1 cycle):
//   Combinational: ROM lookup + signed multiply
//   Register:      Output capture
//
// Timing:
//   Latency:    1 clock cycle (valid_in → valid_out)
//   Throughput: 1 block per clock cycle (after pipeline fills)
//
// ============================================================================

module inverse_quantizer #(
    parameter int COEFF_WIDTH = 24,
    parameter int QOUT_WIDTH  = 16
) (
    input  logic        clk,
    input  logic        rst_n,

    // Input: 4x4 block of quantized coefficients + quantization index
    input  logic        valid_in,
    input  logic signed [QOUT_WIDTH-1:0] qcoeff_in [0:15],
    input  logic [7:0]  qindex,

    // Output: 4x4 block of dequantized coefficients (packed bus)
    // Element i occupies bits [i*COEFF_WIDTH +: COEFF_WIDTH], row-major order
    output logic        valid_out,
    output logic [16*COEFF_WIDTH-1:0] dequant_out
);

    // -----------------------------------------------------------------------
    // Derived parameters
    // -----------------------------------------------------------------------
    localparam int QUANT_W = 11;                        // Quant step size width (max 1847)
    localparam int PROD_W  = QOUT_WIDTH + QUANT_W;     // Full product width (27 bits)

    // -----------------------------------------------------------------------
    // ROM: AV1 DC quantizer step sizes (qindex 0..255)
    // -----------------------------------------------------------------------
    // From libaom: av1_dc_quant_QTX[] for 8-bit depth
    // Range: [4, 1336], fits in 11 bits
    // -----------------------------------------------------------------------
    /* verilator lint_off LITENDIAN */
    logic [QUANT_W-1:0] DC_QUANT_ROM [0:255];

    // -----------------------------------------------------------------------
    // ROM: AV1 AC quantizer step sizes (qindex 0..255)
    // -----------------------------------------------------------------------
    logic [QUANT_W-1:0] AC_QUANT_ROM [0:255];
    /* verilator lint_on LITENDIAN */

    // -----------------------------------------------------------------------
    // ROM initialization (Icarus Verilog compatible)
    // -----------------------------------------------------------------------
    initial begin
    // DC_QUANT_ROM initialization
        DC_QUANT_ROM[0] = 11'd4; DC_QUANT_ROM[1] = 11'd8; DC_QUANT_ROM[2] = 11'd8; DC_QUANT_ROM[3] = 11'd9; DC_QUANT_ROM[4] = 11'd10; DC_QUANT_ROM[5] = 11'd11; DC_QUANT_ROM[6] = 11'd12; DC_QUANT_ROM[7] = 11'd12;
        DC_QUANT_ROM[8] = 11'd13; DC_QUANT_ROM[9] = 11'd14; DC_QUANT_ROM[10] = 11'd15; DC_QUANT_ROM[11] = 11'd16; DC_QUANT_ROM[12] = 11'd17; DC_QUANT_ROM[13] = 11'd18; DC_QUANT_ROM[14] = 11'd19; DC_QUANT_ROM[15] = 11'd19;
        DC_QUANT_ROM[16] = 11'd20; DC_QUANT_ROM[17] = 11'd21; DC_QUANT_ROM[18] = 11'd22; DC_QUANT_ROM[19] = 11'd23; DC_QUANT_ROM[20] = 11'd24; DC_QUANT_ROM[21] = 11'd25; DC_QUANT_ROM[22] = 11'd26; DC_QUANT_ROM[23] = 11'd26;
        DC_QUANT_ROM[24] = 11'd27; DC_QUANT_ROM[25] = 11'd28; DC_QUANT_ROM[26] = 11'd29; DC_QUANT_ROM[27] = 11'd30; DC_QUANT_ROM[28] = 11'd31; DC_QUANT_ROM[29] = 11'd32; DC_QUANT_ROM[30] = 11'd32; DC_QUANT_ROM[31] = 11'd33;
        DC_QUANT_ROM[32] = 11'd34; DC_QUANT_ROM[33] = 11'd35; DC_QUANT_ROM[34] = 11'd36; DC_QUANT_ROM[35] = 11'd37; DC_QUANT_ROM[36] = 11'd38; DC_QUANT_ROM[37] = 11'd38; DC_QUANT_ROM[38] = 11'd39; DC_QUANT_ROM[39] = 11'd40;
        DC_QUANT_ROM[40] = 11'd41; DC_QUANT_ROM[41] = 11'd42; DC_QUANT_ROM[42] = 11'd43; DC_QUANT_ROM[43] = 11'd43; DC_QUANT_ROM[44] = 11'd44; DC_QUANT_ROM[45] = 11'd45; DC_QUANT_ROM[46] = 11'd46; DC_QUANT_ROM[47] = 11'd47;
        DC_QUANT_ROM[48] = 11'd48; DC_QUANT_ROM[49] = 11'd48; DC_QUANT_ROM[50] = 11'd49; DC_QUANT_ROM[51] = 11'd50; DC_QUANT_ROM[52] = 11'd51; DC_QUANT_ROM[53] = 11'd52; DC_QUANT_ROM[54] = 11'd53; DC_QUANT_ROM[55] = 11'd53;
        DC_QUANT_ROM[56] = 11'd54; DC_QUANT_ROM[57] = 11'd55; DC_QUANT_ROM[58] = 11'd56; DC_QUANT_ROM[59] = 11'd57; DC_QUANT_ROM[60] = 11'd57; DC_QUANT_ROM[61] = 11'd58; DC_QUANT_ROM[62] = 11'd59; DC_QUANT_ROM[63] = 11'd60;
        DC_QUANT_ROM[64] = 11'd61; DC_QUANT_ROM[65] = 11'd62; DC_QUANT_ROM[66] = 11'd62; DC_QUANT_ROM[67] = 11'd63; DC_QUANT_ROM[68] = 11'd64; DC_QUANT_ROM[69] = 11'd65; DC_QUANT_ROM[70] = 11'd66; DC_QUANT_ROM[71] = 11'd66;
        DC_QUANT_ROM[72] = 11'd67; DC_QUANT_ROM[73] = 11'd68; DC_QUANT_ROM[74] = 11'd69; DC_QUANT_ROM[75] = 11'd70; DC_QUANT_ROM[76] = 11'd70; DC_QUANT_ROM[77] = 11'd71; DC_QUANT_ROM[78] = 11'd72; DC_QUANT_ROM[79] = 11'd73;
        DC_QUANT_ROM[80] = 11'd74; DC_QUANT_ROM[81] = 11'd74; DC_QUANT_ROM[82] = 11'd75; DC_QUANT_ROM[83] = 11'd76; DC_QUANT_ROM[84] = 11'd77; DC_QUANT_ROM[85] = 11'd78; DC_QUANT_ROM[86] = 11'd78; DC_QUANT_ROM[87] = 11'd79;
        DC_QUANT_ROM[88] = 11'd80; DC_QUANT_ROM[89] = 11'd81; DC_QUANT_ROM[90] = 11'd81; DC_QUANT_ROM[91] = 11'd82; DC_QUANT_ROM[92] = 11'd83; DC_QUANT_ROM[93] = 11'd84; DC_QUANT_ROM[94] = 11'd85; DC_QUANT_ROM[95] = 11'd85;
        DC_QUANT_ROM[96] = 11'd87; DC_QUANT_ROM[97] = 11'd88; DC_QUANT_ROM[98] = 11'd90; DC_QUANT_ROM[99] = 11'd92; DC_QUANT_ROM[100] = 11'd93; DC_QUANT_ROM[101] = 11'd95; DC_QUANT_ROM[102] = 11'd96; DC_QUANT_ROM[103] = 11'd98;
        DC_QUANT_ROM[104] = 11'd99; DC_QUANT_ROM[105] = 11'd101; DC_QUANT_ROM[106] = 11'd102; DC_QUANT_ROM[107] = 11'd104; DC_QUANT_ROM[108] = 11'd105; DC_QUANT_ROM[109] = 11'd107; DC_QUANT_ROM[110] = 11'd108; DC_QUANT_ROM[111] = 11'd110;
        DC_QUANT_ROM[112] = 11'd111; DC_QUANT_ROM[113] = 11'd113; DC_QUANT_ROM[114] = 11'd114; DC_QUANT_ROM[115] = 11'd116; DC_QUANT_ROM[116] = 11'd117; DC_QUANT_ROM[117] = 11'd118; DC_QUANT_ROM[118] = 11'd120; DC_QUANT_ROM[119] = 11'd121;
        DC_QUANT_ROM[120] = 11'd123; DC_QUANT_ROM[121] = 11'd125; DC_QUANT_ROM[122] = 11'd127; DC_QUANT_ROM[123] = 11'd129; DC_QUANT_ROM[124] = 11'd131; DC_QUANT_ROM[125] = 11'd134; DC_QUANT_ROM[126] = 11'd136; DC_QUANT_ROM[127] = 11'd138;
        DC_QUANT_ROM[128] = 11'd140; DC_QUANT_ROM[129] = 11'd142; DC_QUANT_ROM[130] = 11'd144; DC_QUANT_ROM[131] = 11'd146; DC_QUANT_ROM[132] = 11'd148; DC_QUANT_ROM[133] = 11'd150; DC_QUANT_ROM[134] = 11'd152; DC_QUANT_ROM[135] = 11'd154;
        DC_QUANT_ROM[136] = 11'd156; DC_QUANT_ROM[137] = 11'd158; DC_QUANT_ROM[138] = 11'd161; DC_QUANT_ROM[139] = 11'd164; DC_QUANT_ROM[140] = 11'd166; DC_QUANT_ROM[141] = 11'd169; DC_QUANT_ROM[142] = 11'd172; DC_QUANT_ROM[143] = 11'd174;
        DC_QUANT_ROM[144] = 11'd177; DC_QUANT_ROM[145] = 11'd180; DC_QUANT_ROM[146] = 11'd182; DC_QUANT_ROM[147] = 11'd185; DC_QUANT_ROM[148] = 11'd187; DC_QUANT_ROM[149] = 11'd190; DC_QUANT_ROM[150] = 11'd192; DC_QUANT_ROM[151] = 11'd195;
        DC_QUANT_ROM[152] = 11'd199; DC_QUANT_ROM[153] = 11'd202; DC_QUANT_ROM[154] = 11'd205; DC_QUANT_ROM[155] = 11'd208; DC_QUANT_ROM[156] = 11'd211; DC_QUANT_ROM[157] = 11'd214; DC_QUANT_ROM[158] = 11'd217; DC_QUANT_ROM[159] = 11'd220;
        DC_QUANT_ROM[160] = 11'd223; DC_QUANT_ROM[161] = 11'd226; DC_QUANT_ROM[162] = 11'd230; DC_QUANT_ROM[163] = 11'd233; DC_QUANT_ROM[164] = 11'd237; DC_QUANT_ROM[165] = 11'd240; DC_QUANT_ROM[166] = 11'd243; DC_QUANT_ROM[167] = 11'd247;
        DC_QUANT_ROM[168] = 11'd250; DC_QUANT_ROM[169] = 11'd253; DC_QUANT_ROM[170] = 11'd257; DC_QUANT_ROM[171] = 11'd261; DC_QUANT_ROM[172] = 11'd265; DC_QUANT_ROM[173] = 11'd269; DC_QUANT_ROM[174] = 11'd272; DC_QUANT_ROM[175] = 11'd276;
        DC_QUANT_ROM[176] = 11'd280; DC_QUANT_ROM[177] = 11'd284; DC_QUANT_ROM[178] = 11'd288; DC_QUANT_ROM[179] = 11'd292; DC_QUANT_ROM[180] = 11'd296; DC_QUANT_ROM[181] = 11'd300; DC_QUANT_ROM[182] = 11'd304; DC_QUANT_ROM[183] = 11'd309;
        DC_QUANT_ROM[184] = 11'd313; DC_QUANT_ROM[185] = 11'd317; DC_QUANT_ROM[186] = 11'd322; DC_QUANT_ROM[187] = 11'd326; DC_QUANT_ROM[188] = 11'd330; DC_QUANT_ROM[189] = 11'd335; DC_QUANT_ROM[190] = 11'd340; DC_QUANT_ROM[191] = 11'd344;
        DC_QUANT_ROM[192] = 11'd349; DC_QUANT_ROM[193] = 11'd354; DC_QUANT_ROM[194] = 11'd359; DC_QUANT_ROM[195] = 11'd364; DC_QUANT_ROM[196] = 11'd369; DC_QUANT_ROM[197] = 11'd374; DC_QUANT_ROM[198] = 11'd379; DC_QUANT_ROM[199] = 11'd384;
        DC_QUANT_ROM[200] = 11'd389; DC_QUANT_ROM[201] = 11'd395; DC_QUANT_ROM[202] = 11'd400; DC_QUANT_ROM[203] = 11'd406; DC_QUANT_ROM[204] = 11'd411; DC_QUANT_ROM[205] = 11'd417; DC_QUANT_ROM[206] = 11'd423; DC_QUANT_ROM[207] = 11'd429;
        DC_QUANT_ROM[208] = 11'd435; DC_QUANT_ROM[209] = 11'd441; DC_QUANT_ROM[210] = 11'd447; DC_QUANT_ROM[211] = 11'd454; DC_QUANT_ROM[212] = 11'd461; DC_QUANT_ROM[213] = 11'd467; DC_QUANT_ROM[214] = 11'd475; DC_QUANT_ROM[215] = 11'd482;
        DC_QUANT_ROM[216] = 11'd489; DC_QUANT_ROM[217] = 11'd497; DC_QUANT_ROM[218] = 11'd505; DC_QUANT_ROM[219] = 11'd513; DC_QUANT_ROM[220] = 11'd522; DC_QUANT_ROM[221] = 11'd530; DC_QUANT_ROM[222] = 11'd539; DC_QUANT_ROM[223] = 11'd549;
        DC_QUANT_ROM[224] = 11'd559; DC_QUANT_ROM[225] = 11'd569; DC_QUANT_ROM[226] = 11'd579; DC_QUANT_ROM[227] = 11'd590; DC_QUANT_ROM[228] = 11'd602; DC_QUANT_ROM[229] = 11'd614; DC_QUANT_ROM[230] = 11'd626; DC_QUANT_ROM[231] = 11'd640;
        DC_QUANT_ROM[232] = 11'd654; DC_QUANT_ROM[233] = 11'd668; DC_QUANT_ROM[234] = 11'd684; DC_QUANT_ROM[235] = 11'd700; DC_QUANT_ROM[236] = 11'd717; DC_QUANT_ROM[237] = 11'd736; DC_QUANT_ROM[238] = 11'd755; DC_QUANT_ROM[239] = 11'd775;
        DC_QUANT_ROM[240] = 11'd796; DC_QUANT_ROM[241] = 11'd819; DC_QUANT_ROM[242] = 11'd843; DC_QUANT_ROM[243] = 11'd869; DC_QUANT_ROM[244] = 11'd896; DC_QUANT_ROM[245] = 11'd925; DC_QUANT_ROM[246] = 11'd955; DC_QUANT_ROM[247] = 11'd988;
        DC_QUANT_ROM[248] = 11'd1022; DC_QUANT_ROM[249] = 11'd1058; DC_QUANT_ROM[250] = 11'd1098; DC_QUANT_ROM[251] = 11'd1139; DC_QUANT_ROM[252] = 11'd1184; DC_QUANT_ROM[253] = 11'd1232; DC_QUANT_ROM[254] = 11'd1282; DC_QUANT_ROM[255] = 11'd1336;

    // AC_QUANT_ROM initialization
        AC_QUANT_ROM[0] = 11'd4; AC_QUANT_ROM[1] = 11'd8; AC_QUANT_ROM[2] = 11'd9; AC_QUANT_ROM[3] = 11'd10; AC_QUANT_ROM[4] = 11'd11; AC_QUANT_ROM[5] = 11'd12; AC_QUANT_ROM[6] = 11'd13; AC_QUANT_ROM[7] = 11'd14;
        AC_QUANT_ROM[8] = 11'd15; AC_QUANT_ROM[9] = 11'd16; AC_QUANT_ROM[10] = 11'd17; AC_QUANT_ROM[11] = 11'd18; AC_QUANT_ROM[12] = 11'd19; AC_QUANT_ROM[13] = 11'd20; AC_QUANT_ROM[14] = 11'd21; AC_QUANT_ROM[15] = 11'd22;
        AC_QUANT_ROM[16] = 11'd23; AC_QUANT_ROM[17] = 11'd24; AC_QUANT_ROM[18] = 11'd25; AC_QUANT_ROM[19] = 11'd26; AC_QUANT_ROM[20] = 11'd27; AC_QUANT_ROM[21] = 11'd28; AC_QUANT_ROM[22] = 11'd29; AC_QUANT_ROM[23] = 11'd30;
        AC_QUANT_ROM[24] = 11'd31; AC_QUANT_ROM[25] = 11'd32; AC_QUANT_ROM[26] = 11'd33; AC_QUANT_ROM[27] = 11'd34; AC_QUANT_ROM[28] = 11'd35; AC_QUANT_ROM[29] = 11'd36; AC_QUANT_ROM[30] = 11'd37; AC_QUANT_ROM[31] = 11'd38;
        AC_QUANT_ROM[32] = 11'd39; AC_QUANT_ROM[33] = 11'd40; AC_QUANT_ROM[34] = 11'd41; AC_QUANT_ROM[35] = 11'd42; AC_QUANT_ROM[36] = 11'd43; AC_QUANT_ROM[37] = 11'd44; AC_QUANT_ROM[38] = 11'd45; AC_QUANT_ROM[39] = 11'd46;
        AC_QUANT_ROM[40] = 11'd47; AC_QUANT_ROM[41] = 11'd48; AC_QUANT_ROM[42] = 11'd49; AC_QUANT_ROM[43] = 11'd50; AC_QUANT_ROM[44] = 11'd51; AC_QUANT_ROM[45] = 11'd52; AC_QUANT_ROM[46] = 11'd53; AC_QUANT_ROM[47] = 11'd54;
        AC_QUANT_ROM[48] = 11'd55; AC_QUANT_ROM[49] = 11'd56; AC_QUANT_ROM[50] = 11'd57; AC_QUANT_ROM[51] = 11'd58; AC_QUANT_ROM[52] = 11'd59; AC_QUANT_ROM[53] = 11'd60; AC_QUANT_ROM[54] = 11'd61; AC_QUANT_ROM[55] = 11'd62;
        AC_QUANT_ROM[56] = 11'd63; AC_QUANT_ROM[57] = 11'd64; AC_QUANT_ROM[58] = 11'd65; AC_QUANT_ROM[59] = 11'd66; AC_QUANT_ROM[60] = 11'd67; AC_QUANT_ROM[61] = 11'd68; AC_QUANT_ROM[62] = 11'd69; AC_QUANT_ROM[63] = 11'd70;
        AC_QUANT_ROM[64] = 11'd71; AC_QUANT_ROM[65] = 11'd72; AC_QUANT_ROM[66] = 11'd73; AC_QUANT_ROM[67] = 11'd74; AC_QUANT_ROM[68] = 11'd75; AC_QUANT_ROM[69] = 11'd76; AC_QUANT_ROM[70] = 11'd77; AC_QUANT_ROM[71] = 11'd78;
        AC_QUANT_ROM[72] = 11'd79; AC_QUANT_ROM[73] = 11'd80; AC_QUANT_ROM[74] = 11'd81; AC_QUANT_ROM[75] = 11'd82; AC_QUANT_ROM[76] = 11'd83; AC_QUANT_ROM[77] = 11'd84; AC_QUANT_ROM[78] = 11'd85; AC_QUANT_ROM[79] = 11'd86;
        AC_QUANT_ROM[80] = 11'd87; AC_QUANT_ROM[81] = 11'd88; AC_QUANT_ROM[82] = 11'd89; AC_QUANT_ROM[83] = 11'd90; AC_QUANT_ROM[84] = 11'd91; AC_QUANT_ROM[85] = 11'd92; AC_QUANT_ROM[86] = 11'd93; AC_QUANT_ROM[87] = 11'd94;
        AC_QUANT_ROM[88] = 11'd95; AC_QUANT_ROM[89] = 11'd96; AC_QUANT_ROM[90] = 11'd97; AC_QUANT_ROM[91] = 11'd98; AC_QUANT_ROM[92] = 11'd99; AC_QUANT_ROM[93] = 11'd100; AC_QUANT_ROM[94] = 11'd101; AC_QUANT_ROM[95] = 11'd102;
        AC_QUANT_ROM[96] = 11'd104; AC_QUANT_ROM[97] = 11'd106; AC_QUANT_ROM[98] = 11'd108; AC_QUANT_ROM[99] = 11'd110; AC_QUANT_ROM[100] = 11'd112; AC_QUANT_ROM[101] = 11'd114; AC_QUANT_ROM[102] = 11'd116; AC_QUANT_ROM[103] = 11'd118;
        AC_QUANT_ROM[104] = 11'd120; AC_QUANT_ROM[105] = 11'd122; AC_QUANT_ROM[106] = 11'd124; AC_QUANT_ROM[107] = 11'd126; AC_QUANT_ROM[108] = 11'd128; AC_QUANT_ROM[109] = 11'd130; AC_QUANT_ROM[110] = 11'd132; AC_QUANT_ROM[111] = 11'd134;
        AC_QUANT_ROM[112] = 11'd136; AC_QUANT_ROM[113] = 11'd138; AC_QUANT_ROM[114] = 11'd140; AC_QUANT_ROM[115] = 11'd142; AC_QUANT_ROM[116] = 11'd144; AC_QUANT_ROM[117] = 11'd146; AC_QUANT_ROM[118] = 11'd148; AC_QUANT_ROM[119] = 11'd150;
        AC_QUANT_ROM[120] = 11'd152; AC_QUANT_ROM[121] = 11'd155; AC_QUANT_ROM[122] = 11'd158; AC_QUANT_ROM[123] = 11'd161; AC_QUANT_ROM[124] = 11'd164; AC_QUANT_ROM[125] = 11'd167; AC_QUANT_ROM[126] = 11'd170; AC_QUANT_ROM[127] = 11'd173;
        AC_QUANT_ROM[128] = 11'd176; AC_QUANT_ROM[129] = 11'd179; AC_QUANT_ROM[130] = 11'd182; AC_QUANT_ROM[131] = 11'd185; AC_QUANT_ROM[132] = 11'd188; AC_QUANT_ROM[133] = 11'd191; AC_QUANT_ROM[134] = 11'd194; AC_QUANT_ROM[135] = 11'd197;
        AC_QUANT_ROM[136] = 11'd200; AC_QUANT_ROM[137] = 11'd203; AC_QUANT_ROM[138] = 11'd207; AC_QUANT_ROM[139] = 11'd211; AC_QUANT_ROM[140] = 11'd215; AC_QUANT_ROM[141] = 11'd219; AC_QUANT_ROM[142] = 11'd223; AC_QUANT_ROM[143] = 11'd227;
        AC_QUANT_ROM[144] = 11'd231; AC_QUANT_ROM[145] = 11'd235; AC_QUANT_ROM[146] = 11'd239; AC_QUANT_ROM[147] = 11'd243; AC_QUANT_ROM[148] = 11'd247; AC_QUANT_ROM[149] = 11'd251; AC_QUANT_ROM[150] = 11'd255; AC_QUANT_ROM[151] = 11'd260;
        AC_QUANT_ROM[152] = 11'd265; AC_QUANT_ROM[153] = 11'd270; AC_QUANT_ROM[154] = 11'd275; AC_QUANT_ROM[155] = 11'd280; AC_QUANT_ROM[156] = 11'd285; AC_QUANT_ROM[157] = 11'd290; AC_QUANT_ROM[158] = 11'd295; AC_QUANT_ROM[159] = 11'd300;
        AC_QUANT_ROM[160] = 11'd305; AC_QUANT_ROM[161] = 11'd311; AC_QUANT_ROM[162] = 11'd317; AC_QUANT_ROM[163] = 11'd323; AC_QUANT_ROM[164] = 11'd329; AC_QUANT_ROM[165] = 11'd335; AC_QUANT_ROM[166] = 11'd341; AC_QUANT_ROM[167] = 11'd347;
        AC_QUANT_ROM[168] = 11'd353; AC_QUANT_ROM[169] = 11'd359; AC_QUANT_ROM[170] = 11'd366; AC_QUANT_ROM[171] = 11'd373; AC_QUANT_ROM[172] = 11'd380; AC_QUANT_ROM[173] = 11'd387; AC_QUANT_ROM[174] = 11'd394; AC_QUANT_ROM[175] = 11'd401;
        AC_QUANT_ROM[176] = 11'd408; AC_QUANT_ROM[177] = 11'd416; AC_QUANT_ROM[178] = 11'd424; AC_QUANT_ROM[179] = 11'd432; AC_QUANT_ROM[180] = 11'd440; AC_QUANT_ROM[181] = 11'd448; AC_QUANT_ROM[182] = 11'd456; AC_QUANT_ROM[183] = 11'd465;
        AC_QUANT_ROM[184] = 11'd474; AC_QUANT_ROM[185] = 11'd483; AC_QUANT_ROM[186] = 11'd492; AC_QUANT_ROM[187] = 11'd501; AC_QUANT_ROM[188] = 11'd510; AC_QUANT_ROM[189] = 11'd520; AC_QUANT_ROM[190] = 11'd530; AC_QUANT_ROM[191] = 11'd540;
        AC_QUANT_ROM[192] = 11'd550; AC_QUANT_ROM[193] = 11'd560; AC_QUANT_ROM[194] = 11'd571; AC_QUANT_ROM[195] = 11'd582; AC_QUANT_ROM[196] = 11'd593; AC_QUANT_ROM[197] = 11'd604; AC_QUANT_ROM[198] = 11'd615; AC_QUANT_ROM[199] = 11'd627;
        AC_QUANT_ROM[200] = 11'd639; AC_QUANT_ROM[201] = 11'd651; AC_QUANT_ROM[202] = 11'd663; AC_QUANT_ROM[203] = 11'd676; AC_QUANT_ROM[204] = 11'd689; AC_QUANT_ROM[205] = 11'd702; AC_QUANT_ROM[206] = 11'd715; AC_QUANT_ROM[207] = 11'd729;
        AC_QUANT_ROM[208] = 11'd743; AC_QUANT_ROM[209] = 11'd757; AC_QUANT_ROM[210] = 11'd771; AC_QUANT_ROM[211] = 11'd786; AC_QUANT_ROM[212] = 11'd801; AC_QUANT_ROM[213] = 11'd816; AC_QUANT_ROM[214] = 11'd832; AC_QUANT_ROM[215] = 11'd848;
        AC_QUANT_ROM[216] = 11'd864; AC_QUANT_ROM[217] = 11'd881; AC_QUANT_ROM[218] = 11'd898; AC_QUANT_ROM[219] = 11'd915; AC_QUANT_ROM[220] = 11'd933; AC_QUANT_ROM[221] = 11'd951; AC_QUANT_ROM[222] = 11'd969; AC_QUANT_ROM[223] = 11'd988;
        AC_QUANT_ROM[224] = 11'd1007; AC_QUANT_ROM[225] = 11'd1026; AC_QUANT_ROM[226] = 11'd1046; AC_QUANT_ROM[227] = 11'd1066; AC_QUANT_ROM[228] = 11'd1087; AC_QUANT_ROM[229] = 11'd1108; AC_QUANT_ROM[230] = 11'd1129; AC_QUANT_ROM[231] = 11'd1151;
        AC_QUANT_ROM[232] = 11'd1173; AC_QUANT_ROM[233] = 11'd1196; AC_QUANT_ROM[234] = 11'd1219; AC_QUANT_ROM[235] = 11'd1243; AC_QUANT_ROM[236] = 11'd1267; AC_QUANT_ROM[237] = 11'd1292; AC_QUANT_ROM[238] = 11'd1317; AC_QUANT_ROM[239] = 11'd1343;
        AC_QUANT_ROM[240] = 11'd1369; AC_QUANT_ROM[241] = 11'd1396; AC_QUANT_ROM[242] = 11'd1424; AC_QUANT_ROM[243] = 11'd1452; AC_QUANT_ROM[244] = 11'd1481; AC_QUANT_ROM[245] = 11'd1511; AC_QUANT_ROM[246] = 11'd1541; AC_QUANT_ROM[247] = 11'd1572;
        AC_QUANT_ROM[248] = 11'd1604; AC_QUANT_ROM[249] = 11'd1636; AC_QUANT_ROM[250] = 11'd1669; AC_QUANT_ROM[251] = 11'd1703; AC_QUANT_ROM[252] = 11'd1738; AC_QUANT_ROM[253] = 11'd1773; AC_QUANT_ROM[254] = 11'd1809; AC_QUANT_ROM[255] = 11'd1847;
    end

    // ======================================================================
    // Combinational logic: ROM lookup + signed multiply
    // ======================================================================
    // For each coefficient:
    //   1. Look up quant step size (DC for index 0, AC for indices 1..15)
    //   2. Multiply: product = $signed({1'b0, quant_val}) * qcoeff_in[i]
    //   3. Truncate product to COEFF_WIDTH bits for output register
    // ======================================================================

    // Combinational: ROM lookups
    logic [QUANT_W-1:0] comb_dc_quant, comb_ac_quant;

    always_comb begin
        comb_dc_quant = DC_QUANT_ROM[qindex];
        comb_ac_quant = AC_QUANT_ROM[qindex];
    end

    // Combinational: signed multiply for each coefficient
    logic signed [PROD_W-1:0]       comb_product [0:15];
    logic signed [COEFF_WIDTH-1:0]  comb_dequant [0:15];

    always_comb begin
        for (int i = 0; i < 16; i++) begin
            // Select DC or AC quant (position [0][0] = index 0 is DC)
            if (i == 0)
                comb_product[i] = $signed({1'b0, comb_dc_quant}) * qcoeff_in[i];
            else
                comb_product[i] = $signed({1'b0, comb_ac_quant}) * qcoeff_in[i];

            // Truncate to COEFF_WIDTH (24 bits) — valid forward→inverse
            // paths guarantee the product fits
            comb_dequant[i] = comb_product[i][COEFF_WIDTH-1:0];
        end
    end

    // ======================================================================
    // Output pipeline registers
    // ======================================================================
    // Internal unpacked array is packed into the output bus via generate assigns.
    // ======================================================================
    logic signed [COEFF_WIDTH-1:0] dequant_out_reg [0:15];

    always_ff @(posedge clk) begin
        if (!rst_n) begin
            valid_out <= 1'b0;
            for (int i = 0; i < 16; i++) begin
                dequant_out_reg[i] <= '0;
            end
        end else begin
            valid_out <= valid_in;
            if (valid_in) begin
                for (int i = 0; i < 16; i++) begin
                    dequant_out_reg[i] <= comb_dequant[i];
                end
            end
        end
    end

    // Pack the internal unpacked array into the output packed bus
    genvar gi;
    generate
        for (gi = 0; gi < 16; gi++) begin : gen_pack_out
            assign dequant_out[gi*COEFF_WIDTH +: COEFF_WIDTH] = dequant_out_reg[gi];
        end
    endgenerate

endmodule
