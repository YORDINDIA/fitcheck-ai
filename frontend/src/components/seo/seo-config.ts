// Site-wide SEO configuration and per-page metadata

export const SEO_CONFIG = {
  siteName: 'FitCheck AI',
  siteUrl: 'https://fitcheckaiapp.com',
  defaultTitle: 'AI Virtual Closet & Outfit Planner | FitCheck AI',
  defaultDescription:
    'AI virtual closet app: photograph clothes, get weather-aware outfit ideas, virtual try-on, and AI photoshoots. Free digital wardrobe on web, iOS, and Android.',
  defaultOgImage: 'https://fitcheckaiapp.com/og-default.jpg',
  logoImage: 'https://fitcheckaiapp.com/icon-512.png',
  locale: 'en_US',
  themeColor: '#e60023',
  twitterHandle: '@FitCheckAI',
  positioning:
    'FitCheck AI is an AI wardrobe and outfit app that turns photos of your clothes into a digital closet, daily outfit recommendations, virtual try-on, and AI photoshoots. It runs on web, iOS, and Android.',
}

export const PAGE_SEO = {
  landing: {
    title: 'AI Virtual Closet & Outfit Planner | FitCheck AI',
    description:
      'AI virtual closet app: photograph clothes, get weather-aware outfit ideas, virtual try-on, and AI photoshoots. Free digital wardrobe on web, iOS, and Android.',
    path: '/',
  },
  about: {
    title: 'About FitCheck AI | AI Wardrobe & Style App',
    description:
      'FitCheck AI helps you digitize your closet, plan outfits, and look better with less decision fatigue. Learn our mission and product story.',
    path: '/about',
  },
  faq: {
    title: 'FAQ | FitCheck AI Virtual Closet & Outfit Planner',
    description:
      'Answers about AI wardrobe extraction, virtual try-on, photoshoots, pricing, privacy, and how FitCheck AI organizes your clothes.',
    path: '/faq',
  },
  privacy: {
    title: 'Privacy Policy | FitCheck AI',
    description: 'How FitCheck AI collects, stores, and protects your wardrobe photos and account data.',
    path: '/privacy',
  },
  terms: {
    title: 'Terms of Service | FitCheck AI',
    description: 'Terms governing use of the FitCheck AI web app, mobile apps, and related services.',
    path: '/terms',
  },
  support: {
    title: 'Support | FitCheck AI',
    description:
      'Contact FitCheck AI support, report content or abuse, and find privacy and account help.',
    path: '/support',
  },
  blog: {
    title: 'Style & Wardrobe Blog | FitCheck AI',
    description:
      'Guides on digital closets, AI outfit planning, virtual try-on, cost-per-wear, and getting more from clothes you own.',
    path: '/blog',
  },
  features: {
    title: 'Features | AI Wardrobe, Try-On & Outfit Planner | FitCheck AI',
    description:
      'Explore AI wardrobe extraction, virtual try-on, outfit recommendations, photoshoot generator, and wardrobe analytics.',
    path: '/features',
  },
  aiWardrobeExtraction: {
    title: 'AI Wardrobe Extraction | Digitize Your Closet in Minutes',
    description:
      'Upload photos of your clothes, review detected items, colors, and categories, and build a digital wardrobe.',
    path: '/features/ai-wardrobe-extraction',
  },
  virtualTryOn: {
    title: 'AI Virtual Try-On | See Outfits on You Before You Wear Them',
    description:
      'Visualize any outfit from your wardrobe on your body with AI virtual try-on. Mix pieces, save looks, shop with confidence.',
    path: '/features/virtual-try-on',
  },
  aiPhotoshoot: {
    title: 'AI Photoshoot Generator | LinkedIn, Dating & Social Photos',
    description:
      'Create professional-looking photos from your selfies for LinkedIn, dating apps, and social media — without a studio.',
    path: '/features/ai-photoshoot-generator',
  },
  outfitRecommendations: {
    title: 'AI Outfit Recommendations | What to Wear Today',
    description:
      'Get daily outfit ideas from clothes you already own with weather and occasion context.',
    path: '/features/outfit-recommendations',
  },
  wardrobeAnalytics: {
    title: 'Wardrobe Analytics & Cost-Per-Wear | FitCheck AI',
    description:
      'See what you wear, what you ignore, and cost-per-wear for every item. Buy smarter and wear more of your closet.',
    path: '/features/wardrobe-analytics',
  },
  login: {
    title: 'Sign In | FitCheck AI',
    description: 'Sign in to your FitCheck AI account to manage your wardrobe and outfits.',
    path: '/auth/login',
  },
  register: {
    title: 'Create Free Account | FitCheck AI',
    description:
      'Create a free FitCheck AI account, digitize your wardrobe, and get AI outfit ideas from clothes you own.',
    path: '/auth/register',
  },
  dashboard: {
    title: 'Dashboard | FitCheck AI',
    description: 'Your FitCheck AI dashboard — wardrobe, outfits, and recommendations.',
  },
  wardrobe: {
    title: 'My Closet — Digital Wardrobe Organizer | FitCheck AI',
    description:
      'Your closet, organized. Manage your digital wardrobe and virtual closet with FitCheck AI — photograph clothes, catalog every item, and build outfits.',
  },
  outfits: {
    title: 'My Outfits | FitCheck AI',
    description: 'Create and organize outfits with FitCheck AI.',
  },
  calendar: {
    title: 'Outfit Calendar | FitCheck AI',
    description: 'Plan your outfits with the FitCheck AI calendar.',
  },
  recommendations: {
    title: 'Outfit Recommendations | FitCheck AI',
    description: 'Get personalized outfit recommendations based on weather and style.',
  },
  settings: {
    title: 'Settings | FitCheck AI',
    description: 'Manage your FitCheck AI account settings.',
  },
} as const
