# Free and time-limited V2Ray/Xray trial providers

This is a discovery list, not a list of guaranteed live subscription URLs. Some services create a personal configuration only after a user completes a signup or clicks a "create account" button. The collector must not guess account credentials, bypass signup, or harvest private/user-specific links.

## Publicly published feeds included in the automatic collector

- MahsaNet community feeds: https://github.com/mahsanet/MahsaFreeConfig
- Raydikalx verified and all public feeds: https://github.com/0xRadikal/Free-v2ray-Configs
- Free-Nodes public V2Ray subscription: https://github.com/735754647/Free-Nodes

## Trial portals to check manually for newly issued configs

- VPN Jantit, free V2Ray/VLESS accounts advertised for up to 7 days: https://www.vpnjantit.com/free-v2ray-vless-7-days
- OpenTunnel, free Xray/VLESS account creation: https://www.opentunnel.net/xray/
- BrotherSSH, free Xray/VLESS trial/account portal: https://brotherssh.com/xray-vless-grpc
- RapidPing, limited free trial offer; signup/account flow may be required: https://rapidping.io/free-vpn
- GozarX, daily VLESS trial claim; personal rolling link: https://gozarx.net/config
- Vify, public free subscription/config generator: https://vify.mrmeshky.ir/en

## Important limitations

- "Free trial" does not always mean a reusable public subscription feed. Personal links may be tied to an account, device, quota, IP, or expiry date.
- Only provider-published public feed endpoints are automatically imported by `scripts/update_configs.py`.
- Trial pages are recorded here for discovery. They are not scraped for private credentials or personal subscription links.
- A config's presence does not mean it is currently online, safe, or suitable for sensitive traffic. The current collector checks URI syntax and removes duplicates; it does not perform an end-to-end connection test.
- Providers can change terms, quotas, signup requirements, and availability without notice.
